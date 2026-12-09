/* Bounded cancellation for old Darwin UDP/TCP socket paths. SPDX-License-Identifier: MIT */
#ifndef AF6_SOCKET_H
#define AF6_SOCKET_H
#include "af6_clock.h"
#include <errno.h>
#include <fcntl.h>
#include <sys/select.h>
#include <pthread.h>
#include <sys/socket.h>

/* iOS 6 poll() can miss queued zero-length UDP datagrams; select() observes
 * them correctly (verified on iPhone5,2 / 6.1.4). Never use FD_SET out of range:
 * descriptors >= FD_SETSIZE fail with EINVAL. */
static inline int af6_wait_readable(int fd, unsigned timeout_ms) {
  if (fd < 0) { errno = EBADF; return -1; }
  if (fd >= FD_SETSIZE) { errno = EINVAL; return -1; }
  fd_set readable; FD_ZERO(&readable); FD_SET(fd, &readable);
  struct timeval timeout = {(time_t)(timeout_ms / 1000), (suseconds_t)((timeout_ms % 1000) * 1000)};
  return select(fd + 1, &readable, NULL, NULL, &timeout);
}

/* No socket flags are changed. A readiness race can never enter a blocking recv.
 * timeout_ms == 0 waits indefinitely, but tests cancellation every <=100 ms. */
static inline ssize_t af6_recvfrom_cancellable(int fd, void *buffer, size_t capacity,
    struct sockaddr *address, socklen_t *address_size, unsigned timeout_ms) {
  if (fd < 0) { errno = EBADF; return -1; }
  uint64_t deadline = timeout_ms ? af6_mach_now_ns() + (uint64_t)timeout_ms * 1000000ULL : 0;
  socklen_t address_capacity = address_size ? *address_size : 0;
  for (;;) {
    pthread_testcancel();
    unsigned slice = 100;
    if (deadline) {
      uint64_t now = af6_mach_now_ns();
      if (now >= deadline) { errno = EAGAIN; return -1; }
      uint64_t left = (deadline - now + 999999ULL) / 1000000ULL;
      if (left < slice) slice = (unsigned)left;
    }
    int ready = af6_wait_readable(fd, slice);
    pthread_testcancel();
    if (ready < 0) { if (errno == EINTR) continue; return -1; }
    if (!ready) continue;
    socklen_t size = address_capacity;
    ssize_t n = recvfrom(fd, buffer, capacity, MSG_DONTWAIT, address, address_size ? &size : NULL);
    if (n >= 0) { if (address_size) *address_size = size; return n; }
    if (errno == EINTR) continue;
    if (errno == EAGAIN || errno == EWOULDBLOCK) {
      continue;
    }
    return -1;
  }
}

static inline ssize_t af6_recv_cancellable(int fd, void *buffer, size_t capacity, unsigned timeout_ms) {
  return af6_recvfrom_cancellable(fd, buffer, capacity, NULL, NULL, timeout_ms);
}

/* Leaves listen_fd in O_NONBLOCK mode permanently; the accepted fd is returned blocking. */
static inline int af6_accept_cancellable(int listen_fd, struct sockaddr *address, socklen_t *address_size) {
  if (listen_fd < 0) { errno = EBADF; return -1; }
  int flags = fcntl(listen_fd, F_GETFL, 0);
  if (flags < 0) return -1;
  if (!(flags & O_NONBLOCK) && fcntl(listen_fd, F_SETFL, flags | O_NONBLOCK) < 0)
    return -1;
  socklen_t address_capacity = address_size ? *address_size : 0;
  for (;;) {
    pthread_testcancel();
    int ready = af6_wait_readable(listen_fd, 100);
    pthread_testcancel();
    if (ready < 0) { if (errno == EINTR) continue; return -1; }
    if (!ready) continue;
    socklen_t size = address_capacity;
    int client_fd = accept(listen_fd, address, address_size ? &size : NULL);
    if (client_fd >= 0) {
      if (address_size) *address_size = size;
      int cflags = fcntl(client_fd, F_GETFL, 0);
      if (cflags >= 0 && (cflags & O_NONBLOCK))
        (void)fcntl(client_fd, F_SETFL, cflags & ~O_NONBLOCK);
      return client_fd;
    }
    if (errno == EINTR) continue;
    if (errno == EAGAIN || errno == EWOULDBLOCK) {
      continue;
    }
    return -1;
  }
}
#endif
