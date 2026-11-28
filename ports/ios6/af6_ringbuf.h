/* AirFloat6 lock-caller ring buffer helper. SPDX-License-Identifier: MIT */
#ifndef AF6_RINGBUF_H
#define AF6_RINGBUF_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct {
  uint8_t *data;
  size_t capacity;
  size_t read_pos;
  size_t write_pos;
  size_t occupancy;
} af6_ringbuf_t;

static inline void af6_ringbuf_init(af6_ringbuf_t *rb, uint8_t *backing, size_t capacity) {
  rb->data = backing;
  rb->capacity = capacity;
  rb->read_pos = 0;
  rb->write_pos = 0;
  rb->occupancy = 0;
}

static inline void af6_ringbuf_reset(af6_ringbuf_t *rb) {
  rb->read_pos = 0;
  rb->write_pos = 0;
  rb->occupancy = 0;
}

static inline size_t af6_ringbuf_write(af6_ringbuf_t *rb, const uint8_t *src, size_t len) {
  if (!rb || !rb->data || !src || len == 0 || rb->occupancy >= rb->capacity)
    return 0;
  size_t avail = rb->capacity - rb->occupancy;
  size_t to_write = len < avail ? len : avail;
  size_t first = rb->capacity - rb->write_pos;
  if (to_write <= first) {
    memcpy(rb->data + rb->write_pos, src, to_write);
    rb->write_pos += to_write;
    if (rb->write_pos == rb->capacity)
      rb->write_pos = 0;
  } else {
    memcpy(rb->data + rb->write_pos, src, first);
    memcpy(rb->data, src + first, to_write - first);
    rb->write_pos = to_write - first;
  }
  rb->occupancy += to_write;
  return to_write;
}

static inline size_t af6_ringbuf_read(af6_ringbuf_t *rb, uint8_t *dst, size_t len) {
  if (!rb || !rb->data || !dst || len == 0 || rb->occupancy == 0)
    return 0;
  size_t to_read = len < rb->occupancy ? len : rb->occupancy;
  size_t first = rb->capacity - rb->read_pos;
  if (to_read <= first) {
    memcpy(dst, rb->data + rb->read_pos, to_read);
    rb->read_pos += to_read;
    if (rb->read_pos == rb->capacity)
      rb->read_pos = 0;
  } else {
    memcpy(dst, rb->data + rb->read_pos, first);
    memcpy(dst + first, rb->data, to_read - first);
    rb->read_pos = to_read - first;
  }
  rb->occupancy -= to_read;
  return to_read;
}

/* Parallel per-frame tags distinguish scheduled audio from prefill silence. */
static inline size_t af6_ringbuf_fill(af6_ringbuf_t *rb, uint8_t value, size_t len) {
  size_t n = len < rb->capacity - rb->occupancy ? len : rb->capacity - rb->occupancy;
  size_t first = n < rb->capacity - rb->write_pos ? n : rb->capacity - rb->write_pos;
  if (!n) return 0;
  memset(rb->data + rb->write_pos, value, first);
  memset(rb->data, value, n - first);
  rb->write_pos = (rb->write_pos + n) % rb->capacity;
  rb->occupancy += n;
  return n;
}
static inline size_t af6_ringbuf_count_read(af6_ringbuf_t *rb, size_t len) {
  size_t n = len < rb->occupancy ? len : rb->occupancy, count = 0;
  for (size_t i = 0; i < n; i++) count += rb->data[(rb->read_pos + i) % rb->capacity] != 0;
  if (n) rb->read_pos = (rb->read_pos + n) % rb->capacity;
  rb->occupancy -= n;
  return count;
}

#endif
