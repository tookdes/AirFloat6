/* A deadline for a single diagnostic child, including SSH loss. SPDX-License-Identifier: MIT */
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>
#include "af6_clock.h"

static volatile sig_atomic_t stopped;
static void stop(int signal_number) { (void)signal_number; stopped = 1; }
int main(int argc, char **argv) {
  if (argc < 3) return 2;
  char *end; long seconds = strtol(argv[1], &end, 10);
  if (*end || seconds < 1 || seconds > 120) return 2;
  signal(SIGTERM, stop); signal(SIGINT, stop);
  pid_t child = fork();
  if (child < 0) return 2;
  if (!child) {
    signal(SIGTERM, SIG_DFL); signal(SIGINT, SIG_DFL);
    execv(argv[2], argv + 2); perror("execv"); _exit(127);
  }
  uint64_t deadline = af6_mach_now_ns() + (uint64_t)seconds * 1000000000ULL;
  int status;
  for (;;) {
    pid_t result = waitpid(child, &status, WNOHANG);
    if (result == child) return WIFEXITED(status) ? WEXITSTATUS(status) : 1;
    if (result < 0 && errno != EINTR) return 2;
    if (stopped || af6_mach_now_ns() >= deadline) break;
    usleep(10000);
  }
  kill(child, SIGTERM);
  deadline = af6_mach_now_ns() + 2000000000ULL;
  while (af6_mach_now_ns() < deadline) {
    if (waitpid(child, &status, WNOHANG) == child) return stopped ? 0 : 124;
    usleep(10000);
  }
  kill(child, SIGKILL);
  while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
  return 1;
}
