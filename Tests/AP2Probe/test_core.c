#include "probe_core.h"
#include <assert.h>
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
static af_snapshot slot;
static uint32_t done;
static void *stress_writer(void *unused) {
    (void)unused;
    for (uint64_t i=1; i<=300000; i++) {
        af_sample value = {7, (i << 32) | i, (~i << 32) | (uint32_t)~i};
        af_snapshot_write(&slot,&value);
    }
    __atomic_store_n(&done,1,__ATOMIC_RELEASE); return NULL;
}
int main(void) {
    uint64_t ns=0;
    assert(!af_ticks_to_ns(123,1,1,&ns) && ns==123);
    assert(!af_ticks_to_ns(10,125,3,&ns) && ns==416);
    assert(!af_ticks_to_ns(UINT64_MAX,1,1,&ns) && ns==UINT64_MAX);
    assert(!af_ticks_to_ns(UINT64_MAX,2,2,&ns) && ns==UINT64_MAX);
    assert(af_ticks_to_ns(UINT64_MAX,2,1,&ns)==ERANGE);
    assert(af_ticks_to_ns(1,1,0,&ns)==EINVAL);
    assert(af_ticks_to_ns(1,0,1,&ns)==EINVAL);
    assert(af_ticks_to_ns(1,1,1,NULL)==EINVAL);
    assert(__atomic_always_lock_free(4,0));
    uint64_t start=af_now_ns(); usleep(2000); assert(af_now_ns()>start);
    af_sample got;
    assert(!af_snapshot_read(&slot,&got));
    __atomic_store_n(&slot.sequence,3,__ATOMIC_RELEASE);
    assert(!af_snapshot_read(&slot,&got));
    af_sample value={2,UINT64_MAX,UINT64_MAX}; af_snapshot_write(&slot,&value);
    assert(af_snapshot_read(&slot,&got) && value.generation==got.generation && value.time_ns==got.time_ns && value.frames==got.frames);
    memset(&slot,0,sizeof(slot));
    pthread_t thread; assert(!pthread_create(&thread,NULL,stress_writer,NULL));
    unsigned reads=0;
    while (!__atomic_load_n(&done,__ATOMIC_ACQUIRE)) {
        if (af_snapshot_read(&slot,&got)) {
            assert(got.generation==7);
            assert((uint32_t)(got.time_ns>>32)==(uint32_t)got.time_ns);
            assert((uint32_t)(got.frames>>32)==(uint32_t)got.frames);
            assert((uint32_t)got.time_ns==(uint32_t)~got.frames);
            ++reads;
        }
    }
    assert(!pthread_join(thread,NULL)); assert(reads>0);
    char path[128]; snprintf(path,sizeof(path),"/tmp/af6-probe-test-%u.json",(unsigned)getpid());
    assert(!af_probe_shm(40,path));
    assert(!af_probe_ports(0,0,path));
    assert(!af_write_result(path,"{\"test\":true}"));
    assert(!unlink(path));
    assert(af_write_result("/nonexistent-af6-directory/test.json","{}")!=0);
    printf("PASS: conversions, monotonic clock, %u concurrent snapshots, writer restarts, stale SHM, exclusive IPv4/IPv6 sockets, atomic reports\n",reads);
    return 0;
}
