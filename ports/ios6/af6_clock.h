/* AirFloat6 platform glue. SPDX-License-Identifier: MIT */
#ifndef AF6_CLOCK_H
#define AF6_CLOCK_H
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <pthread.h>
#include <mach/mach_time.h>

/* Same quotient/remainder conversion exercised by the Stage A probe. */
static inline int af6_ticks_to_ns(uint64_t ticks, uint32_t numer, uint32_t denom,
                                uint64_t *ns) {
  if (!ns || !numer || !denom) return EINVAL;
  uint64_t whole = ticks / denom;
  uint64_t part = ((ticks % denom) * (uint64_t)numer) / denom;
  if (whole > UINT64_MAX / numer || whole * numer > UINT64_MAX - part) return ERANGE;
  *ns = whole * numer + part;
  return 0;
}
static mach_timebase_info_data_t af6_timebase;
static pthread_once_t af6_timebase_once = PTHREAD_ONCE_INIT;
static void af6_init_timebase(void) {
  if (mach_timebase_info(&af6_timebase) != KERN_SUCCESS) abort();
}
static inline int af6_mach_ticks_to_ns(uint64_t ticks, uint64_t *ns) {
  if (pthread_once(&af6_timebase_once, af6_init_timebase)) return EIO;
  return af6_ticks_to_ns(ticks, af6_timebase.numer, af6_timebase.denom, ns);
}
static inline uint64_t af6_mach_now_ns(void) {
  uint64_t ns;
  if (af6_mach_ticks_to_ns(mach_absolute_time(), &ns))
    abort();
  return ns;
}
#endif
