#include "probe_core.h"
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <signal.h>
#include <pwd.h>
#include <grp.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <netinet/in.h>
#include <unistd.h>
#include <time.h>
#ifdef __APPLE__
#include <mach/mach_time.h>
#include <pthread.h>
static pthread_once_t time_once = PTHREAD_ONCE_INIT;
static mach_timebase_info_data_t timebase;
static void init_timebase(void) { mach_timebase_info(&timebase); }
#endif

int af_ticks_to_ns(uint64_t ticks, uint32_t n, uint32_t d, uint64_t *ns) {
    if (!ns || !n || !d) return EINVAL;
    uint64_t whole = ticks / d;
    uint64_t remainder = ((ticks % d) * (uint64_t)n) / d;
    if (whole > UINT64_MAX / n || whole * n > UINT64_MAX - remainder) return ERANGE;
    *ns = whole * n + remainder;
    return 0;
}
uint64_t af_now_ns(void) {
#ifdef __APPLE__
    uint64_t ns = 0;
    pthread_once(&time_once, init_timebase);
    if (af_ticks_to_ns(mach_absolute_time(), timebase.numer, timebase.denom, &ns)) abort();
    return ns;
#else
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts)) abort();
    return (uint64_t)ts.tv_sec * 1000000000ULL + ts.tv_nsec;
#endif
}
void af_snapshot_write(af_snapshot *s, const af_sample *v) {
    uint32_t seq = __atomic_load_n(&s->sequence, __ATOMIC_RELAXED);
    /* A new writer may recover an odd sequence left by a crashed writer. */
    uint32_t odd = (seq & 1) ? seq : seq + 1;
    __atomic_store_n(&s->sequence, odd, __ATOMIC_SEQ_CST);
    __atomic_store_n(&s->generation, v->generation, __ATOMIC_RELAXED);
    __atomic_store_n(&s->time_hi, (uint32_t)(v->time_ns >> 32), __ATOMIC_RELAXED);
    __atomic_store_n(&s->time_lo, (uint32_t)v->time_ns, __ATOMIC_RELAXED);
    __atomic_store_n(&s->frames_hi, (uint32_t)(v->frames >> 32), __ATOMIC_RELAXED);
    __atomic_store_n(&s->frames_lo, (uint32_t)v->frames, __ATOMIC_RELAXED);
    __atomic_store_n(&s->sequence, odd + 1, __ATOMIC_RELEASE);
}
int af_snapshot_read(const af_snapshot *s, af_sample *v) {
    uint32_t a = __atomic_load_n(&s->sequence, __ATOMIC_ACQUIRE);
    if (!a || (a & 1)) return 0;
    af_sample tmp;
    tmp.generation = __atomic_load_n(&s->generation, __ATOMIC_RELAXED);
    tmp.time_ns = (uint64_t)__atomic_load_n(&s->time_hi, __ATOMIC_RELAXED) << 32;
    tmp.time_ns |= __atomic_load_n(&s->time_lo, __ATOMIC_RELAXED);
    tmp.frames = (uint64_t)__atomic_load_n(&s->frames_hi, __ATOMIC_RELAXED) << 32;
    tmp.frames |= __atomic_load_n(&s->frames_lo, __ATOMIC_RELAXED);
    __atomic_thread_fence(__ATOMIC_ACQUIRE);
    uint32_t b = __atomic_load_n(&s->sequence, __ATOMIC_ACQUIRE);
    if (a != b) return 0;
    *v = tmp;
    return 1;
}
int af_write_result(const char *path, const char *json) {
    if (!path) { puts(json); return 0; }
    char tmp[PATH_MAX];
    if (snprintf(tmp, sizeof(tmp), "%s.tmp.XXXXXX", path) >= (int)sizeof(tmp)) return ENAMETOOLONG;
    int fd = mkstemp(tmp);
    if (fd < 0) return errno;
    int error = 0;
    if (fchmod(fd, 0600)) error = errno;
    size_t left = strlen(json); const char *p = json;
    while (!error && left) {
        ssize_t n = write(fd, p, left);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) { error = n ? errno : EIO; break; }
        p += n; left -= (size_t)n;
    }
    if (!error && fsync(fd)) error = errno;
    if (close(fd) && !error) error = errno;
    if (!error && rename(tmp, path)) error = errno;
    if (error) unlink(tmp);
    return error;
}
static int bind_port(int family, unsigned port, unsigned *actual) {
    int fd = socket(family, SOCK_DGRAM, 0);
    if (fd < 0) return -1;
    if (family == AF_INET6) {
        int yes = 1;
        if (setsockopt(fd, IPPROTO_IPV6, IPV6_V6ONLY, &yes, sizeof(yes))) goto fail;
        struct sockaddr_in6 a; memset(&a, 0, sizeof(a));
        a.sin6_family = AF_INET6; a.sin6_port = htons((uint16_t)port);
        if (bind(fd, (struct sockaddr *)&a, sizeof(a))) goto fail;
        socklen_t len = sizeof(a);
        if (getsockname(fd, (struct sockaddr *)&a, &len)) goto fail;
        *actual = ntohs(a.sin6_port);
    } else {
        struct sockaddr_in a; memset(&a, 0, sizeof(a));
        a.sin_family = AF_INET; a.sin_port = htons((uint16_t)port);
        if (bind(fd, (struct sockaddr *)&a, sizeof(a))) goto fail;
        socklen_t len = sizeof(a);
        if (getsockname(fd, (struct sockaddr *)&a, &len)) goto fail;
        *actual = ntohs(a.sin_port);
    }
    return fd;
fail: {
    int e = errno; close(fd); errno = e; return -1;
}}
static int ports_impl(unsigned base, unsigned hold, const char *path, int drop_mobile) {
    unsigned initial_uid = (unsigned)geteuid();
    int drop_error = 0;
    if (base > 65534 || hold > 3600) return EINVAL;
    struct record { int fd, error, exclusive; unsigned port; int family; } r[4];
    int passed = 1;
    for (unsigned i = 0; i < 4; i++) {
        r[i].family = i < 2 ? AF_INET : AF_INET6;
        r[i].port = base ? base + (i % 2) : 0;
        r[i].exclusive = 0;
        r[i].fd = bind_port(r[i].family, r[i].port, &r[i].port);
        r[i].error = r[i].fd < 0 ? errno : 0;
        if (r[i].error) { passed = 0; continue; }
        /* A second socket must fail WITHOUT SO_REUSEADDR or SO_REUSEPORT. */
        unsigned again = r[i].port;
        int duplicate = bind_port(r[i].family, r[i].port, &again);
        int e = errno;
        if (duplicate >= 0) close(duplicate);
        r[i].exclusive = duplicate < 0 && e == EADDRINUSE;
        if (!r[i].exclusive) passed = 0;
    }
    if (drop_mobile) {
        struct passwd *mobile = getpwnam("mobile");
        if (!mobile) drop_error = ENOENT;
        else if (geteuid() != 0) drop_error = EPERM;
        else if (setgroups(1, &mobile->pw_gid) || setgid(mobile->pw_gid) || setuid(mobile->pw_uid)) drop_error = errno;
        else if (geteuid() != mobile->pw_uid || getegid() != mobile->pw_gid) drop_error = EPERM;
        if (!drop_error) for (unsigned i = 0; i < 4; i++) {
            struct sockaddr_storage addr; socklen_t len = sizeof(addr);
            if (r[i].fd >= 0 && getsockname(r[i].fd, (struct sockaddr *)&addr, &len)) drop_error = errno;
        }
        if (drop_error) passed = 0;
    }
    for (unsigned sec = 0; sec < hold; sec++) sleep(1);
    char out[2048]; size_t used = (size_t)snprintf(out, sizeof(out),
        "{\"schema\":1,\"test\":\"ports\",\"passed\":%s,\"uid\":%u,\"base_port\":%u,\"hold_seconds\":%u,\"bindings\":[",
        passed ? "true":"false", (unsigned)geteuid(), base, hold);
    for (unsigned i = 0; i < 4; i++) {
        used += (size_t)snprintf(out + used, sizeof(out) - used,
            "%s{\"family\":\"%s\",\"port\":%u,\"errno\":%d,\"exclusive\":%s}",
            i ? ",":"", r[i].family == AF_INET ? "ipv4":"ipv6", r[i].port, r[i].error,
            r[i].exclusive ? "true":"false");
        if (r[i].fd >= 0) close(r[i].fd);
    }
    snprintf(out + used, sizeof(out) - used,
        "],\"initial_uid\":%u,\"drop_mobile\":%s,\"drop_errno\":%d}",
        initial_uid, drop_mobile ? "true":"false", drop_error);
    int e = af_write_result(path, out);
    return e ? e : passed ? 0 : EADDRINUSE;
}
int af_probe_ports(unsigned base, unsigned hold, const char *path) {
    return ports_impl(base, hold, path, 0);
}
int af_probe_ports_drop_mobile(const char *path) { return ports_impl(319, 2, path, 1); }
static int writer(const char *name, uint32_t generation, unsigned iterations, int leave_odd) {
    int fd = shm_open(name, O_RDWR, 0);
    if (fd < 0) return 10;
    af_snapshot *s = mmap(NULL, sizeof(*s), PROT_READ|PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (s == MAP_FAILED) return 11;
    if (leave_odd) {
        __atomic_store_n(&s->sequence, 101, __ATOMIC_SEQ_CST);
        kill(getpid(), SIGKILL); return 12;
    }
    for (unsigned i = 1; i <= iterations; i++) {
        af_sample v = {generation, af_now_ns(), (uint64_t)i << 32 | i};
        af_snapshot_write(s, &v);
        usleep(1000);
    }
    munmap(s, sizeof(*s)); return 0;
}
static int writer_round(const char *name, af_snapshot *s, uint32_t generation,
                        unsigned iterations, unsigned *reads, uint64_t *max_age) {
    pid_t pid = fork();
    if (pid < 0) return errno;
    if (!pid) _exit(writer(name, generation, iterations, 0));
    uint64_t last_time = 0, last_frames = 0;
    uint64_t deadline = af_now_ns() + ((uint64_t)iterations * 5 + 5000) * 1000000ULL;
    int status = 0, error = 0, seen = 0, reaped = 0;
    for (;;) {
        af_sample v;
        if (af_snapshot_read(s, &v) && v.generation == generation) {
            uint64_t now = af_now_ns();
            if (v.time_ns < last_time || v.frames < last_frames || v.time_ns > now ||
                (uint32_t)v.frames != (uint32_t)(v.frames >> 32)) error = EPROTO;
            uint64_t age = now >= v.time_ns ? now - v.time_ns : UINT64_MAX;
            if (age > *max_age) *max_age = age;
            last_time = v.time_ns; last_frames = v.frames; ++*reads; seen = 1;
        }
        pid_t done = waitpid(pid, &status, WNOHANG);
        if (done == pid) { reaped = 1; break; }
        if (done < 0 && errno != EINTR) { error = errno; reaped = errno == ECHILD; break; }
        if (af_now_ns() > deadline) { error = ETIMEDOUT; kill(pid, SIGTERM); break; }
        usleep(500);
    }
    if (error && !reaped) { kill(pid, SIGTERM); while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {} }
    if (!error && (!WIFEXITED(status) || WEXITSTATUS(status) || !seen)) error = ECHILD;
    return error;
}
int af_probe_shm(unsigned iterations, const char *path) {
    if (!iterations || iterations > 100000) return EINVAL;
    char name[32]; snprintf(name, sizeof(name), "/af6probe-%u", (unsigned)getpid());
    int fd = shm_open(name, O_RDWR|O_CREAT|O_EXCL, 0600);
    int error = fd < 0 ? errno : 0;
    af_snapshot *s = MAP_FAILED; unsigned reads = 0; uint64_t max_age = 0;
    int reopened = 0, rejected = 0, recovered = 0, stale = 0, cleaned = 0;
    if (!error && ftruncate(fd, sizeof(*s))) error = errno;
    if (!error) { s = mmap(NULL, sizeof(*s), PROT_READ|PROT_WRITE, MAP_SHARED, fd, 0); if (s == MAP_FAILED) error = errno; }
    if (fd >= 0) close(fd);
    if (!error) {
        memset(s, 0, sizeof(*s));
        error = writer_round(name, s, 1, iterations, &reads, &max_age);
    }
    if (!error) {
        error = writer_round(name, s, 2, iterations, &reads, &max_age);
        reopened = !error;
    }
    if (!error) {
        pid_t pid = fork(); int status = 0;
        if (pid < 0) error = errno;
        else if (!pid) _exit(writer(name, 3, 1, 1));
        else {
            while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
            af_sample sample;
            rejected = WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL && !af_snapshot_read(s, &sample);
            if (!rejected) error = EPROTO;
        }
    }
    if (!error) {
        error = writer_round(name, s, 4, iterations, &reads, &max_age);
        recovered = !error;
    }
    if (s != MAP_FAILED) munmap(s, sizeof(*s));
    /* A stale object must not be silently truncated or stolen. */
    if (fd >= 0) {
        int duplicate = shm_open(name, O_RDWR|O_CREAT|O_EXCL, 0600);
        stale = duplicate < 0 && errno == EEXIST;
        if (duplicate >= 0) close(duplicate);
        if (shm_unlink(name) == 0) {
            int gone = shm_open(name, O_RDWR, 0);
            cleaned = gone < 0 && errno == ENOENT;
            if (gone >= 0) close(gone);
        }
        if ((!stale || !cleaned) && !error) error = EPROTO;
    }
    char out[1024]; snprintf(out, sizeof(out),
        "{\"schema\":1,\"test\":\"clock-shm\",\"passed\":%s,\"errno\":%d,\"uid\":%u,"
        "\"clock\":\"%s\",\"iterations_per_generation\":%u,\"snapshots_read\":%u,"
        "\"max_snapshot_age_ns\":%" PRIu64 ",\"writer_reopened\":%s,\"incomplete_write_rejected\":%s,"
        "\"writer_restart_recovered\":%s,\"stale_object_protected\":%s,\"cleanup_verified\":%s}",
        error ? "false":"true", error, (unsigned)geteuid(),
#ifdef __APPLE__
        "mach_absolute_time",
#else
        "CLOCK_MONOTONIC-host-only",
#endif
        iterations, reads, max_age, reopened?"true":"false", rejected?"true":"false",
        recovered?"true":"false", stale?"true":"false", cleaned?"true":"false");
    int output_error = af_write_result(path, out);
    return output_error ? output_error : error;
}
