/* Byte-only private ioctl ABI: shared by the MT7620 driver and rc recovery worker.
 * No pointers, native integers, keys, or NVRAM writes cross this interface. */
#ifndef YKL1_RECOVERY_H
#define YKL1_RECOVERY_H
#define YK_RECOVERY_FLAG 0x594b
#define YK_RECOVERY_VERSION 1
#define YK_SCAN_QUERY 0
#define YK_SCAN_START 1
struct yk_scan {
 unsigned char version, action, scanning, accepted, serial;
 unsigned char ssid_len, ssid[32], preferred[6], allow_fallback;
 unsigned char found, preferred_seen, channel, bssid[6];
 signed char rssi;
};
static __inline int yk_equal(const unsigned char *a, const unsigned char *b, unsigned n)
{
 unsigned i;
 for (i = 0; i < n; i++) if (a[i] != b[i]) return 0;
 return 1;
}
static __inline int yk_has_preferred(const struct yk_scan *q)
{
 unsigned i;
 for (i = 0; i < 6; i++) if (q->preferred[i]) return 1;
 return 0;
}
/* Order-independent preference: a visible preferred BSSID blocks fallback even
 * when its SSID or security no longer matches. Never downgrade authentication. */
static __inline void yk_consider(struct yk_scan *q, unsigned channel,
 const unsigned char *ssid, unsigned len, const unsigned char *bssid,
 signed char rssi, int compatible)
{
 unsigned i;
 int preferred;
 if (channel < 1 || channel > 14) return;
 preferred = yk_has_preferred(q) && yk_equal(q->preferred, bssid, 6);
 if (preferred) {
  q->preferred_seen = 1;
  if (q->found && !yk_equal(q->bssid, q->preferred, 6)) q->found = 0;
 }
 if (!compatible || !q->ssid_len || q->ssid_len > 32 || len != q->ssid_len ||
     !yk_equal(q->ssid, ssid, len)) return;
 if (!preferred && yk_has_preferred(q) &&
     (q->preferred_seen || !q->allow_fallback)) return;
 if (!q->found || preferred || rssi > q->rssi) {
  q->found = 1; q->channel = channel; q->rssi = rssi;
  for (i = 0; i < 6; i++) q->bssid[i] = bssid[i];
 }
}
#endif
