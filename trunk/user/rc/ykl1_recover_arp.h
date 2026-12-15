#ifndef YKL1_RECOVER_ARP_H
#define YKL1_RECOVER_ARP_H
#include <string.h>
static inline void yk_arp_request(unsigned char p[28], const unsigned char mac[6],
 const unsigned char ip[4], const unsigned char gateway[4])
{
 memset(p, 0, 28); p[1]=1; p[2]=8; p[4]=6; p[5]=4; p[7]=1;
 memcpy(p+8, mac, 6); memcpy(p+14, ip, 4); memcpy(p+24, gateway, 4);
}
static inline int yk_arp_reply(const unsigned char *p, unsigned n,
 const unsigned char mac[6], const unsigned char ip[4], const unsigned char gateway[4])
{
 static const unsigned char zero[6]={0};
 return n >= 28 && p[0]==0 && p[1]==1 && p[2]==8 && p[3]==0 &&
  p[4]==6 && p[5]==4 && p[6]==0 && p[7]==2 && !(p[8]&1) &&
  memcmp(p+8,zero,6) && !memcmp(p+14,gateway,4) &&
  !memcmp(p+18,mac,6) && !memcmp(p+24,ip,4);
}
/* 1=fresh reply, 0=timeout, -1=unavailable/invalid local configuration. */
int ykl1_probe_gateway(const char *ifname, const char *gateway);
#endif
