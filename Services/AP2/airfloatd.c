/* Small launchd supervisor. No network input or audio is handled as root. MIT. */
#include "af6_clock.h"
#include <errno.h>
#include <fcntl.h>
#include <grp.h>
#include <inttypes.h>
#include <pwd.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include <time.h>

static volatile sig_atomic_t exiting, reload_requested;
static pid_t timing_pid, receiver_pid;
static unsigned generation;
static void signal_handler(int sig) {
  if (sig == SIGHUP) reload_requested = 1; else exiting = 1;
}
static void stop_child(pid_t *pid, unsigned grace_s) {
  if (*pid <= 0) return;
  kill(*pid, SIGTERM);
  uint64_t deadline = af6_mach_now_ns() + (uint64_t)grace_s * 1000000000ULL;
  int status;
  while (af6_mach_now_ns() < deadline) {
    pid_t result = waitpid(*pid, &status, WNOHANG);
    if (result == *pid || (result < 0 && errno == ECHILD)) { *pid = 0; return; }
    usleep(20000);
  }
  kill(*pid, SIGKILL);
  while (waitpid(*pid, &status, 0) < 0 && errno == EINTR) {}
  *pid = 0;
}
/* Write only on child/generation change, plus a 10 s heartbeat, to spare NAND. */
static void write_state(int force) {
  static pid_t last_timing = -1, last_receiver = -1;
  static unsigned last_generation = ~0U;
  static uint64_t last_written;
  uint64_t now = af6_mach_now_ns();
  if (!force && timing_pid == last_timing && receiver_pid == last_receiver &&
      generation == last_generation && now - last_written < 10000000000ULL) return;
  const char *temp = "/var/run/airfloat6/status.json.tmp";
  int fd = open(temp, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0644);
  if (fd < 0) return;
  /* umask(077) would otherwise leave the documented status file root-only. */
  if (fchmod(fd, 0644) != 0) { close(fd); return; }
  FILE *f = fdopen(fd, "w");
  if (!f) { close(fd); return; }
  fprintf(f, "{\"schema\":1,\"supervisor_pid\":%d,\"nqptp_pid\":%d,\"receiver_pid\":%d,"
    "\"generation\":%u,\"mode\":\"airplay2\",\"now_ns\":%" PRIu64 "}\n",
    getpid(), timing_pid, receiver_pid, generation, af6_mach_now_ns());
  if (fclose(f) == 0 && rename(temp, "/var/run/airfloat6/status.json") == 0) {
    last_timing = timing_pid; last_receiver = receiver_pid;
    last_generation = generation; last_written = now;
  }
}
static pid_t spawn_child(int receiver) {
  pid_t pid = fork();
  if (pid != 0) return pid;
  signal(SIGTERM, SIG_DFL); signal(SIGINT, SIG_DFL); signal(SIGHUP, SIG_DFL);
  if (receiver) {
    struct passwd *mobile = getpwnam("mobile");
    if (!mobile || initgroups("mobile", mobile->pw_gid) || setgid(mobile->pw_gid) ||
        setuid(mobile->pw_uid) || getuid() != mobile->pw_uid || geteuid() != mobile->pw_uid || setuid(0) == 0)
      _exit(126);
    setenv("HOME", "/var/mobile", 1);
    setenv("AF6_STATUS_PATH", "/var/mobile/Library/AirFloat/service-audio.json", 1);
    /* This diagnostic identity changes per process; the AirPlay identity is stable in config. */
    time_t now = time(NULL); struct tm utc; gmtime_r(&now, &utc);
    char id[40], suffix[10]; strftime(id, sizeof(id), "%Y%m%dT%H%M%SZ", &utc);
    snprintf(suffix, sizeof(suffix), "-%06x", (unsigned)getpid() & 0xffffff);
    strlcat(id, suffix, sizeof(id)); setenv("AF6_RUN_ID", id, 1);
    execl("/usr/local/libexec/airfloat6/shairport-sync", "shairport-sync", "-c",
          "/var/mobile/Library/AirFloat/ap2.conf", (char *)NULL);
  } else {
    /* NQPTP's iOS patch binds 319/320 then irreversibly drops to mobile. */
    execl("/usr/local/libexec/airfloat6/nqptp", "nqptp", "-v", (char *)NULL);
  }
  perror("airfloatd exec"); _exit(127);
}
int main(int argc, char **argv) {
  if (argc == 2 && strcmp(argv[1], "--version") == 0) { puts("airfloatd 0.1.0 (iOS 6 AP2 prototype)"); return 0; }
  if (argc != 1 || getuid() != 0 || geteuid() != 0) return 2;
  umask(077);
  struct rlimit core = {0,0}; setrlimit(RLIMIT_CORE, &core);
  if (mkdir("/var/run/airfloat6", 0755) != 0 && errno != EEXIST) return 4;
  if (chmod("/var/run/airfloat6", 0755) != 0) return 4;
  /* Lock is in a root-owned directory, not the mobile-owned configuration tree. */
  int lock = open("/var/run/airfloat6/lock", O_RDWR | O_CREAT | O_NOFOLLOW, 0600);
  if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB)) return 3;
  fcntl(lock, F_SETFD, FD_CLOEXEC);
  signal(SIGCHLD, SIG_DFL);
  int log_flags = fcntl(STDERR_FILENO, F_GETFL);
  if (log_flags >= 0) fcntl(STDERR_FILENO, F_SETFL, log_flags | O_APPEND);
  signal(SIGTERM, signal_handler); signal(SIGINT, signal_handler); signal(SIGHUP, signal_handler);
  setvbuf(stderr, NULL, _IOLBF, 0);
  uint64_t timing_started = 0, receiver_started = 0, next_timing = 0, next_receiver = 0;
  unsigned timing_failures = 0, receiver_failures = 0;
  while (!exiting) {
    uint64_t now = af6_mach_now_ns();
    int status;
    if (timing_pid > 0 && waitpid(timing_pid, &status, WNOHANG) == timing_pid) {
      fprintf(stderr, "airfloatd: NQPTP exited (%d); restarting dependent receiver\n", status);
      timing_pid = 0; stop_child(&receiver_pid, 8);
      if (now - timing_started > 10000000000ULL) timing_failures = 0;
      unsigned delay = 1U << (timing_failures < 5 ? timing_failures++ : 5);
      next_timing = now + (uint64_t)delay * 1000000000ULL;
    }
    if (receiver_pid > 0 && waitpid(receiver_pid, &status, WNOHANG) == receiver_pid) {
      fprintf(stderr, "airfloatd: receiver exited (%d)\n", status);
      receiver_pid = 0;
      if (now - receiver_started > 10000000000ULL) receiver_failures = 0;
      unsigned delay = 1U << (receiver_failures < 5 ? receiver_failures++ : 5);
      next_receiver = now + (uint64_t)delay * 1000000000ULL;
    }
    if (reload_requested) {
      reload_requested = 0; stop_child(&receiver_pid, 8); next_receiver = 0;
    }
    if (!timing_pid && now >= next_timing) {
      timing_pid = spawn_child(0); timing_started = now;
      if (timing_pid < 0) { timing_pid = 0; next_timing = now + 5000000000ULL; }
      next_receiver = now + 500000000ULL;
    }
    if (timing_pid && !receiver_pid && now >= next_receiver) {
      receiver_pid = spawn_child(1); receiver_started = now; generation++;
      if (receiver_pid < 0) { receiver_pid = 0; next_receiver = now + 5000000000ULL; }
    }
    write_state(0);
    /* Preserve the open log inode inherited by children. No unbounded growth. */
    struct stat st;
    if (fstat(STDERR_FILENO, &st) == 0 && S_ISREG(st.st_mode) && st.st_size > 1048576)
      if (ftruncate(STDERR_FILENO, 0) != 0) perror("airfloatd: log truncate");
    usleep(200000);
  }
  stop_child(&receiver_pid, 8); stop_child(&timing_pid, 3); write_state(1);
  close(lock);
  return 0;
}
