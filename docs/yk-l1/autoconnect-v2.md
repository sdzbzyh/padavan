# YK-L1 bridge revision 2

## Connection policy

At each automatic connection scan, prefer the configured BSSID if it appears
on a valid channel in the scan table. Only if absent, accept other BSSIDs with
an exactly matching nonempty SSID and compatible authentication/encryption.
Use the existing PSK. Sort eligible candidates using the driver's existing RSSI
selection and retry logic. Do not overwrite the configured preference when
selecting a fallback. A later reconnection scan can select the preferred AP again.
This is not periodic roaming back while a fallback link is healthy.

If the preferred BSSID is visible but authentication fails, do not fall back.
"Absent" means absent from that scan, not proof that the AP is permanently gone;
radio loss or missed beacons can therefore permit fallback. Same SSID plus the
existing PSK is not a guarantee of AP identity. This relaxation is intentional.

## Preserved profile and existing settings

- sw_mode=3 / IP_Bridged, NAT=0, local DHCP server=0.
- Management address 192.168.6.2/24 on factory defaults; static LAN mode.
- Client-only radio configuration: no ordinary AP interface brought UP.
- USB and IPv6 compiled in. Do not enable local RA/DHCPv6 or IPv6 routing as a
  substitute for downstream IPv6 forwarding. Existing tested MAT is retained.
- Uplink SSID/PSK/preferred BSSID injected privately by the existing build step.
- Default initial channel 4, auto-connect enabled; scan selects actual channel.

Existing NVRAM survives firmware upgrades. In this opt-in profile only, startup
migrates pre-revision-2 settings once to bridge/no NAT/no DHCP/non-WISP and enables
auto-connect. It does not overwrite credentials or the management address.
The revision marker lives in NVRAM; until saved by an ordinary configuration
commit it may be applied again on reboot, which is idempotent. After it is saved,
manual changes to auto-connect are respected. No factory reset is required.

## Validation boundaries

Host tests compile actual candidate expressions/presence scan. They cover exact
SSID matching, preferred present/absent, another channel, reappearance, and
lifecycle wiring. Full firmware CI is required to validate target compilation.
Hardware handover, loss/recovery and external inbound PCDN service testing are
still pending; successful build alone does not establish these properties.

Use a Padavan upgrade image for the currently installed Padavan, not the old
OpenWrt migration script or raw mtd writes. The build artifact contains credentials
and must not be redistributed. Keep a working old image/config as rollback.

## Built image

- Source commit: e629f32ef830cfe79abbdd99daf400379748d4cb
- Successful build: https://github.com/sdzbzyh/padavan/actions/runs/48209034449
- Firmware artifact: firmware-youku-yk-l1-bridge (16239314202)
- Independent cloud inspection: https://github.com/sdzbzyh/padavan/actions/runs/48212185408
- Image size: 6,894,049 bytes
- SHA256: acdeb735bc50ab1cf0a6a73a635575a44156f68756fc628e4ff73ecafba2b8e8
- Header/payload CRC, YK-L1 product, SquashFS boundary/size and baked uplink/
  management-address presence checks passed. Hardware tested: false.

Download the original firmware artifact, extract its .trx, and verify the image
hash (not the ZIP hash). Upgrade from Padavan Web UI retaining settings, without
factory reset. Existing-NVRAM profile migration enables auto-connect on startup.
Do not use the historical OpenWrt migration package on Padavan.
The inspection bundle contains historical generic NOT-sysupgrade warnings;
these refer to OpenWrt cross-firmware migration, not a Padavan Web UI upgrade.
