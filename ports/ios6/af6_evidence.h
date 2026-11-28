/* Diagnostics contain counters only, never pairing or audio key material. MIT. */
#ifndef AF6_EVIDENCE_H
#define AF6_EVIDENCE_H
#include <stdint.h>
enum { AF6_AUTH = 1, AF6_DECRYPT = 2, AF6_DECODE = 3, AF6_CLASSIC = 4 };
void af6_evidence_event(unsigned kind, int connection, uint64_t count);
void af6_evidence_clock(uint64_t master, uint64_t local_sample);
#endif
