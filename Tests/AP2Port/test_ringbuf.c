/* Host unit tests for af6_ringbuf.h and af6_mach_ticks_to_ns. */
#include "af6_clock.h"
#include "af6_ringbuf.h"
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void test_ringbuf_wrap_and_multichunk(void) {
  uint8_t storage[16];
  af6_ringbuf_t rb;
  af6_ringbuf_init(&rb, storage, sizeof(storage));

  /* Fill 12 bytes, read 10 -> read_pos=10, write_pos=12, occupancy=2 */
  uint8_t in1[12];
  for (size_t i = 0; i < sizeof(in1); i++) in1[i] = (uint8_t)(i + 1);
  assert(af6_ringbuf_write(&rb, in1, sizeof(in1)) == 12);
  assert(rb.occupancy == 12);

  uint8_t out1[10] = {0};
  assert(af6_ringbuf_read(&rb, out1, sizeof(out1)) == 10);
  assert(memcmp(out1, in1, 10) == 0);
  assert(rb.occupancy == 2);

  /* Write 20 bytes in chunks (buffer only has 14 free -> partial write + wrap) */
  uint8_t in2[20];
  for (size_t i = 0; i < sizeof(in2); i++) in2[i] = (uint8_t)(100 + i);
  const uint8_t *src = in2;
  size_t remaining = sizeof(in2);

  size_t w1 = af6_ringbuf_write(&rb, src, remaining);
  assert(w1 == 14);
  assert(rb.occupancy == 16);
  src += w1;
  remaining -= w1;
  assert(remaining == 6);

  /* Drain 10 bytes (2 from in1 + 8 from in2) */
  uint8_t out2[10] = {0};
  assert(af6_ringbuf_read(&rb, out2, sizeof(out2)) == 10);
  assert(out2[0] == 11 && out2[1] == 12);
  assert(memcmp(out2 + 2, in2, 8) == 0);
  assert(rb.occupancy == 6);

  /* Finish writing the remaining 6 bytes of in2 (verifies pointer advance) */
  size_t w2 = af6_ringbuf_write(&rb, src, remaining);
  assert(w2 == 6);
  assert(rb.occupancy == 12);

  /* Drain remaining 12 bytes -> must equal in2[8..19] */
  uint8_t out3[16] = {0};
  assert(af6_ringbuf_read(&rb, out3, sizeof(out3)) == 12);
  assert(memcmp(out3, in2 + 8, 12) == 0);
  assert(rb.occupancy == 0);

  /* Underrun read returns 0 */
  assert(af6_ringbuf_read(&rb, out3, 4) == 0);

  /* Reset clears occupancy */
  assert(af6_ringbuf_write(&rb, in1, 5) == 5);
  af6_ringbuf_reset(&rb);
  assert(rb.occupancy == 0 && rb.read_pos == 0 && rb.write_pos == 0);
}

static void test_mach_ticks_helper(void) {
  uint64_t ns0 = 123, ns1 = 0, ns2 = 0;
  assert(af6_mach_ticks_to_ns(0, &ns0) == 0 && ns0 == 0);
  uint64_t t1 = mach_absolute_time();
  assert(af6_mach_ticks_to_ns(t1, &ns1) == 0 && ns1 > 0);
  uint64_t t2 = mach_absolute_time();
  assert(af6_mach_ticks_to_ns(t2, &ns2) == 0 && ns2 >= ns1);
}

int main(void) {
  test_ringbuf_wrap_and_multichunk();
  test_mach_ticks_helper();
  puts("PASS: ring buffer wrap/multi-chunk and Mach ticks helper");
  return 0;
}
