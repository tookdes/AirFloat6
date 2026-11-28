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
static void *acceptor(void *socket) {
  pthread_cleanup_push(cleanup, NULL);
  af6_accept_cancellable(*(int *)socket, NULL, NULL);
  pthread_cleanup_pop(1);
  return NULL;
}
static void cancel_waiter(void *(*entry)(void *), int *fd) {
  pthread_t thread; void *value; cleanup_ran = 0;
  assert(pthread_create(&thread, NULL, entry, fd) == 0);
  usleep(5000); uint64_t start = af6_mach_now_ns();
  assert(pthread_cancel(thread) == 0 && pthread_join(thread, &value) == 0);
  assert(value == PTHREAD_CANCELED && cleanup_ran);
  assert(af6_mach_now_ns() - start < 500000000ULL);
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
    cancel_waiter(receiver, &fd);
  }
  int listener = socket(AF_INET, SOCK_STREAM, 0);
  assert(listener >= 0); local.sin_port = 0;
  assert(bind(listener, (struct sockaddr *)&local, sizeof(local)) == 0);
  assert(listen(listener, 1) == 0);
  for (unsigned i = 0; i < 10; i++) cancel_waiter(acceptor, &listener);
  length = sizeof(local);
  assert(getsockname(listener, (struct sockaddr *)&local, &length) == 0);
  int client = socket(AF_INET, SOCK_STREAM, 0);
  assert(client >= 0 && connect(client, (struct sockaddr *)&local, length) == 0);
  source_size = sizeof(source);
  int accepted = af6_accept_cancellable(listener, (struct sockaddr *)&source, &source_size);
  assert(accepted >= 0 && source.sin_family == AF_INET);
  assert(send(client, expected, sizeof(expected), 0) == sizeof(expected));
  assert(af6_recv_cancellable(accepted, actual, sizeof(actual), 1000) == sizeof(expected));
  assert(memcmp(actual, expected, sizeof(expected)) == 0);
  for (unsigned i = 0; i < 10; i++) cancel_waiter(receiver, &accepted);
  close(client);
  assert(af6_recv_cancellable(accepted, actual, sizeof(actual), 1000) == 0);
  close(accepted); close(listener);
  assert(af6_accept_cancellable(listener, NULL, NULL) == -1 && errno == EBADF);
  alarm(0);
  close(fd); close(sender);
  start = af6_mach_now_ns();
  assert(af6_recvfrom_cancellable(fd, actual, sizeof(actual), NULL, NULL, 0) == -1 && errno == EBADF);
  assert(af6_mach_now_ns() - start < 100000000ULL);
  assert(af6_recvfrom_cancellable(-1, actual, sizeof(actual), NULL, NULL, 0) == -1 && errno == EBADF);
  puts("PASS: UDP/TCP payload, EOF, timeout, closed fd and 40 bounded receive/accept cancellation + cleanup cycles");
}
