/* Fresh local gateway reachability, independent of the driver's BSSID cache.
 * One broadcast ARP request, bounded one-second receive window. No ICMP/DNS,
 * neighbour-table deletion, route changes, interface changes or flash writes. */
#include <string.h>
#include <unistd.h>
#include <errno.h>
#include <sys/socket.h>
#include <sys/ioctl.h>
#include <sys/select.h>
#include <net/if.h>
#include <netpacket/packet.h>
#include <net/ethernet.h>
#include <arpa/inet.h>
#include <time.h>
#include "ykl1_recover_arp.h"

int ykl1_probe_gateway(const char *ifname, const char *gateway)
{
 int fd, index, result = -1;
 struct ifreq ifr;
 struct sockaddr_ll peer;
 struct in_addr gw, ip, mask;
 unsigned char mac[6], packet[28], received[2048];
 struct timespec start, current;
 if (!gateway || inet_pton(AF_INET, gateway, &gw) != 1 || !gw.s_addr) return -1;
 fd = socket(AF_PACKET, SOCK_DGRAM, htons(ETH_P_ARP));
 if (fd < 0) return -1;
 if (fd >= FD_SETSIZE) goto done;
 memset(&ifr, 0, sizeof(ifr));
 strncpy(ifr.ifr_name, ifname, IFNAMSIZ - 1);
 if (ioctl(fd, SIOCGIFINDEX, &ifr)) goto done;
 index = ifr.ifr_ifindex;
 if (ioctl(fd, SIOCGIFHWADDR, &ifr)) goto done;
 memcpy(mac, ifr.ifr_hwaddr.sa_data, 6);
 if (ioctl(fd, SIOCGIFADDR, &ifr)) goto done;
 ip = ((struct sockaddr_in *)&ifr.ifr_addr)->sin_addr;
 if (ioctl(fd, SIOCGIFNETMASK, &ifr)) goto done;
 mask = ((struct sockaddr_in *)&ifr.ifr_netmask)->sin_addr;
 if (!ip.s_addr || !mask.s_addr || ip.s_addr == gw.s_addr ||
     (ip.s_addr & mask.s_addr) != (gw.s_addr & mask.s_addr) ||
     (gw.s_addr & ~mask.s_addr) == 0 ||
     (gw.s_addr & ~mask.s_addr) == ~mask.s_addr) goto done;
 memset(&peer, 0, sizeof(peer));
 peer.sll_family = AF_PACKET; peer.sll_protocol = htons(ETH_P_ARP);
 peer.sll_ifindex = index;
 if (bind(fd, (struct sockaddr *)&peer, sizeof(peer))) goto done;
 peer.sll_halen = 6; memset(peer.sll_addr, 0xff, 6);
 yk_arp_request(packet, mac, (unsigned char *)&ip.s_addr, (unsigned char *)&gw.s_addr);
 if (sendto(fd, packet, sizeof(packet), 0, (struct sockaddr *)&peer, sizeof(peer)) != sizeof(packet)) goto done;
 if (clock_gettime(CLOCK_MONOTONIC, &start)) goto done;
 result = 0;
 for (;;) {
  fd_set readers;
  struct timeval wait;
  long remaining;
  int ready;
  ssize_t n;
  socklen_t size = sizeof(peer);
  if (clock_gettime(CLOCK_MONOTONIC, &current)) { result = -1; break; }
  remaining = 1000000L - (current.tv_sec-start.tv_sec)*1000000L -
              (current.tv_nsec-start.tv_nsec)/1000L;
  if (remaining <= 0) break;
  wait.tv_sec = remaining/1000000L; wait.tv_usec = remaining%1000000L;
  FD_ZERO(&readers); FD_SET(fd, &readers);
  ready = select(fd+1, &readers, NULL, NULL, &wait);
  if (ready < 0) { if (errno == EINTR) continue; result = -1; break; }
  if (!ready) break;
  n = recvfrom(fd, received, sizeof(received), MSG_DONTWAIT, (struct sockaddr *)&peer, &size);
  if (n < 0) { if (errno == EINTR || errno == EAGAIN) continue; result = -1; break; }
  if (peer.sll_ifindex == index && peer.sll_pkttype != PACKET_OUTGOING &&
      yk_arp_reply(received, (unsigned)n, mac, (unsigned char *)&ip.s_addr,
                   (unsigned char *)&gw.s_addr)) { result = 1; break; }
 }
done:
 close(fd);
 return result;
}
