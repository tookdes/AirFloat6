/* Exercises the same receive helper used by real AP2 threads. MIT. */
#include "af6_socket.h"
#include <arpa/inet.h>
#include <assert.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static int cleanup_ran;
static void cleanup(void *unused) { (void)unused; cleanup_ran = 1; }
static void *receiver(void *socket) {
  pthread_cleanup_push(cleanup, NULL);
  char data[32];
  af6_recvfrom_cancellable(*(int *)socket, data, sizeof(data), NULL, NULL, 0);
  pthread_cleanup_pop(1);
  return NULL;
}
int main(void) {
  int fd = socket(AF_INET, SOCK_DGRAM, 0), sender = socket(AF_INET, SOCK_DGRAM, 0);
  assert(fd >= 0 && sender >= 0);
  struct sockaddr_in local; memset(&local, 0, sizeof(local));
  local.sin_family = AF_INET; local.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  assert(bind(fd, (struct sockaddr *)&local, sizeof(local)) == 0);
  socklen_t length = sizeof(local); assert(getsockname(fd, (struct sockaddr *)&local, &length) == 0);
  const unsigned char expected[] = {0,1,255,13,10,0,17};
  assert(sendto(sender, expected, sizeof(expected), 0, (struct sockaddr *)&local, length) == sizeof(expected));
  unsigned char actual[32]; struct sockaddr_in source; socklen_t source_size = sizeof(source);
  assert(af6_recvfrom_cancellable(fd, actual, sizeof(actual), (struct sockaddr *)&source, &source_size, 1000) == sizeof(expected));
  assert(memcmp(actual, expected, sizeof(expected)) == 0 && source.sin_family == AF_INET);
  assert(sendto(sender, expected, 0, 0, (struct sockaddr *)&local, length) == 0);
  assert(af6_recvfrom_cancellable(fd, actual, sizeof(actual), NULL, NULL, 1000) == 0);
  uint64_t start = af6_mach_now_ns();
  assert(af6_recvfrom_cancellable(fd, actual, sizeof(actual), NULL, NULL, 50) == -1 && errno == EAGAIN);
  assert(af6_mach_now_ns() - start >= 40000000ULL);
  /* Guard against the regression itself hanging a device test indefinitely. */
  alarm(8);
  for (unsigned i = 0; i < 20; i++) {
    pthread_t thread; void *value; cleanup_ran = 0;
    assert(pthread_create(&thread, NULL, receiver, &fd) == 0);
    usleep(5000); start = af6_mach_now_ns();
    assert(pthread_cancel(thread) == 0 && pthread_join(thread, &value) == 0);
    assert(value == PTHREAD_CANCELED && cleanup_ran);
    assert(af6_mach_now_ns() - start < 500000000ULL);
  }
  alarm(0);
  close(fd); close(sender);
  start = af6_mach_now_ns();
  assert(af6_recvfrom_cancellable(fd, actual, sizeof(actual), NULL, NULL, 0) == -1 && errno == EBADF);
  assert(af6_mach_now_ns() - start < 100000000ULL);
  assert(af6_recvfrom_cancellable(-1, actual, sizeof(actual), NULL, NULL, 0) == -1 && errno == EBADF);
  puts("PASS: UDP payload/empty datagram/timeout/closed fd and 20 bounded cancellation + cleanup cycles");
}
