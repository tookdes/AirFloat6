/* SPDX-License-Identifier: MIT
 * iPhoneOS 10.3 public SDK omits this BSD header. The ports only use IFT_ETHER
 * when selecting an AF_LINK Ethernet/Wi-Fi MAC for their stable clock ID.
 * Value from the BSD IANA interface-type ABI (ethernetCsmacd = 6).
 */
#ifndef AF6_NET_IF_TYPES_H
#define AF6_NET_IF_TYPES_H
#define IFT_ETHER 0x6
#endif
