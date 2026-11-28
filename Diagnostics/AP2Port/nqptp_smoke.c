/* Exercise the real smi11 control/mapping path as mobile. SPDX-License-Identifier: MIT */
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <unistd.h>
#include "nqptp-shm-structures.h"

int main(int argc, char **argv) {
  if (getuid() == 0) return 1;
  if (argc == 3 && strcmp(argv[1], "--check-absent") == 0 &&
      (strncmp(argv[2], "/af6b-", 6) == 0 || strncmp(argv[2], "/af6c-", 6) == 0)) {
    int fd = shm_open(argv[2], O_RDONLY, 0);
    if (fd >= 0) { close(fd); return 5; }
    if (errno != ENOENT) return 6;
    printf("PASS: diagnostic shared memory removed: %s\n", argv[2]);
    return 0;
  }
  if (argc != 1) return 2;
  char name[32], command[64];
  snprintf(name, sizeof(name), "/af6b-%u", (unsigned)getpid());
  snprintf(command, sizeof(command), "%s T", name);
  int socket_fd = socket(AF_INET, SOCK_DGRAM, 0), fd = -1;
  struct sockaddr_in address;
  memset(&address, 0, sizeof(address));
  address.sin_family = AF_INET; address.sin_port = htons(NQPTP_CONTROL_PORT);
  address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  if (socket_fd < 0 || sendto(socket_fd, command, strlen(command) + 1, 0,
      (struct sockaddr *)&address, sizeof(address)) < 0) return 2;
  close(socket_fd);
  for (int i = 0; i < 100; i++) {
    fd = shm_open(name, O_RDONLY, 0);
    if (fd >= 0) break;
    usleep(10000);
  }
  if (fd < 0) { perror("shm_open"); return 3; }
  int result = 4;
  struct stat st;
  if (fstat(fd, &st) || st.st_size < (off_t)sizeof(struct shm_structure) ||
      st.st_uid != getuid() || (st.st_mode & 0777) != 0600) goto done;
  struct shm_structure *memory = mmap(NULL, sizeof(*memory), PROT_READ, MAP_SHARED, fd, 0);
  if (memory == MAP_FAILED) goto done;
  struct shm_structure first, second;
  /* Same two-copy/barrier reader as the pinned Shairport baseline. */
  __sync_synchronize(); memcpy(&first, memory, sizeof(first));
  __sync_synchronize(); memcpy(&second, memory, sizeof(second));
  if (first.version == NQPTP_SHM_STRUCTURES_VERSION &&
      memcmp(&first.main, &second.secondary, sizeof(first.main)) == 0 &&
      first.main.master_clock_id == 0) {
    printf("PASS: name=%s uid=%u smi=%u bytes=%u owner=%u mode=%o; idle clock (no PTP master claimed)\n", name,
           (unsigned)getuid(), first.version, (unsigned)st.st_size,
           (unsigned)st.st_uid, (unsigned)(st.st_mode & 0777));
    result = 0;
  }
  munmap(memory, sizeof(*memory));
done:
  close(fd);
  /* The daemon owns this diagnostic region and removes it on shutdown.
   * The runner separately checks ENOENT, as mobile, after unloading the job. */
  return result;
}
