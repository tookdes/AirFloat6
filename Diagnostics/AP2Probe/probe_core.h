#ifndef AF_PROBE_CORE_H
#define AF_PROBE_CORE_H
#include <stdint.h>
#include <stddef.h>

/* Only 32-bit atomics: do not introduce libatomic or torn uint64_t accesses on ARMv7. */
typedef struct {
    uint32_t sequence;
    uint32_t generation;
    uint32_t time_hi;
    uint32_t time_lo;
    uint32_t frames_hi;
    uint32_t frames_lo;
} af_snapshot;
typedef struct { uint32_t generation; uint64_t time_ns; uint64_t frames; } af_sample;

int af_ticks_to_ns(uint64_t ticks, uint32_t numerator, uint32_t denominator, uint64_t *ns);
uint64_t af_now_ns(void);
void af_snapshot_write(af_snapshot *slot, const af_sample *sample);
int af_snapshot_read(const af_snapshot *slot, af_sample *sample);
/* Return zero on pass. Results are JSON; no process outside this probe is killed. */
int af_probe_ports(unsigned base_port, unsigned hold_seconds, const char *result_path);
int af_probe_ports_drop_mobile(const char *result_path);
int af_probe_shm(unsigned iterations, const char *result_path);
int af_write_result(const char *path, const char *json);
#endif
