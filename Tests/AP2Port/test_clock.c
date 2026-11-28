/* SPDX-License-Identifier: MIT */
#include "af6_clock.h"
#include <assert.h>
#include <stdio.h>
#include <unistd.h>

int main(void) {
  const uint64_t ticks[] = {0, 1, UINT32_MAX, UINT64_MAX / 3, UINT64_MAX - 1, UINT64_MAX};
  const uint32_t ratios[][2] = {{1, 1}, {125, 3}, {1000000000, 24000000},
                                {UINT32_MAX, 1}, {1, UINT32_MAX}, {UINT32_MAX, UINT32_MAX}};
  for (unsigned i = 0; i < sizeof(ticks) / sizeof(*ticks); i++) {
    for (unsigned j = 0; j < sizeof(ratios) / sizeof(*ratios); j++) {
      __uint128_t exact = (__uint128_t)ticks[i] * ratios[j][0] / ratios[j][1];
      uint64_t ns = 0;
      int result = af6_ticks_to_ns(ticks[i], ratios[j][0], ratios[j][1], &ns);
      assert(result == (exact > UINT64_MAX ? ERANGE : 0));
      if (!result) assert(ns == (uint64_t)exact);
    }
  }
  uint64_t ns;
  assert(af6_ticks_to_ns(1, 0, 1, &ns) == EINVAL);
  assert(af6_ticks_to_ns(1, 1, 0, &ns) == EINVAL);
  assert(af6_ticks_to_ns(1, 1, 1, NULL) == EINVAL);
  uint64_t before = af6_mach_now_ns();
  usleep(10000);
  assert(af6_mach_now_ns() > before);
  puts("PASS: port Mach clock conversion and overflow boundaries");
  return 0;
}
