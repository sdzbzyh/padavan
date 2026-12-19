# YK-L1 private uplink identity build

Scope: default-on in private bridge/client-only mode; set `ykl1_privacy=0` and
commit to opt out. No Factory, EEPROM or bootloader writes. Management bridge/LAN
MAC and IP are not deliberately changed. It is a privacy feature, not evidence
that the upstream rejected the old MAC or a fix for every disconnect.

Each generated radio profile gets a new locally administered unicast random base
from /dev/urandom, aligned for the MT7620 multiple-BSSID rules. The existing driver
MacAddress profile parser and full radio initialization program the actual MAC
registers. APCLI derives its wireless identity using the existing chipset rules.
Virtual interfaces survive close/open, so APCLI now refreshes both CurrentAddress
and its netdev address from the newly initialized base before ApCliIfUp. Merely
changing a Linux netdev address would not synchronize firmware/authentication state.

Rotation occurs on boot and full radio reconnect/restart (including recovery's
restart_wifi_rt handoff and Web Apply). Retransmitted probes/authentication and
legacy immediate driver reconnect attempts within one radio session keep the same
identity. This intentionally does NOT randomize every packet or authentication
retry. A healthy running link is not reset just to rotate. Actual over-air identity,
reconnect and downstream IPv4/public IPv6 still require hardware testing.

The random base affects the radio internally as well as its derived APCLI address;
it does not enable main/guest AP broadcasts. Profiles may be regenerated while
running, but a new base only takes effect on full radio initialization. No random
MAC is persisted to NVRAM. An entropy read failure is logged and profile generation
fails without truncating the prior profile; this is not a fail-closed anonymity
system. Do not treat randomization as bypassing upstream admission controls.

For the private profile, LAN DHCP client omits its hostname option if DHCP is
later selected (the normal management setup is static). LLTD, WINS/NetBIOS name
service and miniupnpd announcements are suppressed even if older NVRAM enabled
them; generated Samba config disables NetBIOS and omits the machine server string.
No mDNS/Avahi daemon is integrated by this rc tree. This does not filter downstream
clients' DHCP/mDNS/NetBIOS traffic, remove upstream cached names, anonymize arbitrary
user scripts/services, or guarantee that protocol fingerprints are unrecognizable.
USB itself remains enabled; WINS/UPnP/LLTD discovery is intentionally unavailable
in this privacy mode. SMB by IP, if configured, is separate from name discovery.

Validation: execute production randomness helper with partial reads, EINTR, EOF
and errors; execute the actual chipset address derivation using different bases
and check APCLI Open syncs before join. Compile changed rc units with real project
headers. Existing recovery and packet-probe regressions must continue to pass.
Hardware: compare `ifconfig apcli0` before/after a full radio reconnect, check the
upstream client table/packet capture, and retest downstream IPv4 and IPv6. Capture
DHCP/discovery traffic for strict no-name verification; firmware source checks
alone do not prove absence of all name leaks.
