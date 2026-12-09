# Stable bridge baseline and experimental auto-connect

This supersedes revision-2 instructions that enabled automatic connection during
startup migration. Revision 2 linked successfully but did not pass data until the
radio was reinitialized in fixed-channel mode on the real device.

## Stable (normal youku/yk-l1-bridge build)

- Auto-connect default is 0. The rc accessor returns 0 regardless of an inherited
  rt_sta_auto=1; config generation and startup both use that accessor. The stored
  preference is not erased, and a driver ioctl is not a supported bypass.
- Startup migration retains bridge/NAT0/DHCP0/non-WISP corrections but no longer
  enables auto-connect. Credentials and management address remain unchanged.
- Fixed initial channel 4 remains site-specific, not future-proof channel following.
- Client-only AP-down setup, USB and IPv6/MAT remain unchanged.

## Experimental (same board, explicit build override)

Append CONFIG_FIRMWARE_YKL1_AUTOCONNECT_EXPERIMENTAL=y to the configuration.
This defines a separate userspace gate. Defaults use auto-connect=1, but existing
NVRAM wins: a saved rt_sta_auto=0 stays disabled. Only a controlled test should
explicitly opt in after checking rollback and wired management.

Both variants retain preferred/current BSSID separation and exact SSID matching.
Automatic scans now send the configured SSID instead of wildcard probes, reject
an already-running scan before disabling the client, and report scan start,
candidate choice and no-match outcomes without printing keys. A full candidate
list no longer writes a zero entry past the end of the table.

These are defensive changes and diagnostics, NOT a proven fix for the observed
post-association data failure. Existing scan-end state/channel/bandwidth/queue
restore logic is intentionally not changed without hardware evidence.

## Work still required before experimental deployment

- Multiple-miss threshold/retained preferred-AP search state and bounded backoff
  before fallback (currently absence in one directed scan still permits fallback).
- Whole-state-machine regression, not just expression/lifecycle tests.
- Hardware: cold start, no target, target returns, channel changes, authentication
  failure, reconnect; verify IPv4 renewal and IPv6 data/inbound after recovery.
- A data-liveness probe must distinguish ICMP filtering from actual link failure.
  No ping-triggered reconnect loop is added.

## Build/release controls

Host regressions now run in validation CI (full history for baseline comparisons).
YK-L1 artifacts include build-manifest.json with commit, configuration digest,
profile, image CRC/geometry/SHA256, and explicit unvalidated-runtime status.
The manifest verifies image structure and requested feature config, not execution
of the resulting code on hardware. Credentials are never copied to this manifest.
The private image artifact remains short-lived and must not be redistributed.

Build stable first. Do not flash an experimental image merely because CI passes.
The currently working device should be left unchanged until a controlled test.
