# YK-L1 disconnect recovery build

## Why this is a new backend

The fixed-channel baseline cannot follow an unmanaged upstream AP that changes
channels. The Web UI's AP channel=auto is not STA channel-follow. The previous
legacy ApCliAutoConnect backend associated but failed data-plane tests; this
build leaves it disabled and does not call it to start or finish a connection.

A supervised rc worker (`/sbin/ykl1_recover`) replaces that backend. It is enabled
by CONFIG_FIRMWARE_YKL1_RECOVERY=y in the private bridge template, even on upgrade
with old NVRAM. No factory reset or post-flash manual script installation is needed.
Do not combine it with CONFIG_FIRMWARE_YKL1_AUTOCONNECT_EXPERIMENTAL=y.

## State and timing

1. Allow 45 seconds after worker startup for the ordinary fixed-channel join.
2. Poll association every 5 seconds, but do NOT equate BSSID with a usable link.
   After startup grace, send a fresh broadcast ARP request from br0 to the local
   configured gateway every 15 seconds, with a one-second bounded receive window.
   Three consecutive timeouts override a nonzero BSSID and permit recovery. A fresh
   reply resets misses. Probe errors/invalid configuration are not counted as loss.
   This does not use cached neighbour entries, public ping, DNS, or IPv6 policing.
3. Disable legacy auto-connect and the client; start a full directed SSID scan.
4. Wait for completion, at most 30 seconds. The versioned byte-only ioctl reports
   raw SSID/BSSID/channel/security-filtered candidate selection. It does not format
   a text table or return keys. A scan serial rejects replaced scans. The actual
   ioctl entry must preserve flags (fixed in 94b4ce1d4).
5. Prefer the configured BSSID regardless of RSSI. Only after three completed
   scans missing it may a compatible exact-SSID fallback be selected. A visible
   preferred BSSID with wrong security is not absence. Existing credentials remain.
6. Publish a runtime-only channel/BSSID plan and notify PID 1 `restart_wifi_rt`,
   the same rc notification used by Web Apply when channel changes. PID 1 calls
   restart_wifi_rt(radio_on,1): stop interfaces, generate final profile, open
   interfaces. The worker exits rather than restarting itself. Profile generation
   uses the selected channel/BSSID only when source SSID, configured preference,
   source channel, authentication, crypto, mode and radio still match. Credentials
   and configured preference are never replaced. A RAM-only hold prevents another
   automatic restart for 120 seconds, including across worker replacement.
7. Scan/plan failure retries use 10,20,40,80,120-second capped backoff. Healthy
   gateway-reachable links are not scanned or forcibly roamed to the preference.
   A gateway outage with a still-healthy radio can also trigger a bounded scan and
   restart: ARP cannot distinguish upstream failure from wireless data failure.

These are scheduling bounds, not a guarantee of recovery within a fixed time:
RF conditions, authentication and the driver's own beacon-loss detection add delay.
A reported association is not a complete IPv4/IPv6 or PCDN inbound acceptance test.

## Safety and preserved behavior

- No persistent NVRAM write/commit on reconnect; runtime plans use temporary keys; the successful runtime channel is not flashed
  repeatedly. Startup initially uses the saved/default channel, then recovers if needed.
- No bridge membership, management IP, NAT, DHCP, RA/DHCPv6, MAC or USB changes.
- Recovery uses the existing pure-client restart path; it does not enable an AP.
- Mode/radio/interface and configured SSID/preference are rechecked before apply.
- Failed scans/commands re-enable the client if configuration is unchanged; radio
  shutdown cancels the worker. Singleton flock plus watchdog supervision avoids
  two workers. Signal cancellation prevents later setting commands.
- `nvram set ykl1_recovery=0; nvram commit` disables future recovery. It is not a
  request to bring an AP up or to change management connectivity.
- Status: `cat /tmp/ykl1-recovery.status`; events appear under `YK-L1 recovery` in
  `/tmp/syslog.log`. Status also includes associated, arp (1=reply,0=timeout,-1=unavailable)
  and consecutive misses, refreshed at least every 60 seconds outside scan waits.
  No SSID/PSK is printed by the worker.

The legacy text-survey path also had an independently confirmed overflow: a
32-byte SSID can produce 66 printable hex characters but its scratch buffer had
33 bytes. Buffer and per-row/caller-capacity sizing are corrected. This is not
claimed to be the proven cause of the earlier auto-connect data failure.

## Validation / acceptance

Host tests compile the actual worker (router API declarations mocked), driver
adapter, shared candidate selector and scheduler. Test preference ordering,
security/SSID rejection, Unicode/maximum length, scan replacement, ABI/bounds,
startup grace, disconnect debounce, healthy-link suppression and capped backoff.
CI must cross-compile both rc and the proprietary driver, run regressions, inspect
image CRC/layout and generate a `profile=recovery` manifest.

Hardware still required: upgrade retaining settings, boot with AP already on a
new channel, change channel while connected, AP absent/reappears, fallback with
same SSID, and IPv4 DHCP/public IPv6/inbound business after each recovery. A passing
build does not prove these tests. Do not intentionally cut the only remote access
path to test. Keep the prior fixed-channel image/config as rollback.

## Full review after build 48691694984 failed

The previous inline-macro fix passed the driver compile, but the rc stage failed:
`net_wifi.c:417: SIGTERM undeclared`. Review also found the new code called a
nonexistent project C API `killall()`, which the mock-only worker tests could not
catch. Use the existing `kill_services()` API instead, and pause watchdog recovery
supervision with a temporary NVRAM flag during radio teardown/startup. No flash
write is introduced by that pause flag.

Worker cleanup now separately restores a client it disabled when the feature is
turned off or SIGTERM arrives during scanning. Cleanup still refuses to re-enable
an explicitly stopped radio/interface or apply to a changed SSID/preference.
This fixes the prior cancellation path leaving a usable interface disabled.

Expanded tests compile net_wifi.c, watchdog.c, rc.c and the worker with real
project headers and implicit declarations treated as errors (host-only stime
prototype for glibc compatibility). An executable mock harness runs the complete
production worker through healthy link, channel recovery, command failure/retry,
SIGTERM, feature disable, radio off, config change, failed query, busy scan and
unsupported ABI. This complements, not replaces, MIPS compilation/hardware tests.

CI diagnostics now distinguish real compiler/make failures from OpenSSL banners,
strip echoed workflow commands, and can inspect a previous failed run's logs on a
runner. The recovery manifest additionally requires a real ykl1_recover -> rc
symlink and MIPS ELF rc containing the backend in the final rootfs, preventing a
successful image build from silently omitting the worker.

## Hardware failure on 9a3747a and scan acceptance follow-up

User tested boot with stored channel 12 while upstream was on 7. After more than
three minutes there was no association. The running worker logged repeated
`scan-not-started`; changing only the channel to 7 and applying connected. This
invalidates automatic-recovery acceptance for that image, despite successful
compilation and image inspection. Current healthy channel 7 must not be disrupted
just to reproduce this remotely.

Review found a concrete asynchronous handshake bug: ApSiteSurvey enqueues a scan
and calls MlmeHandler, but MlmeHandler returns immediately if another handler is
already running. The old binary ioctl treated ApScanRunning() immediately after
that call as the acceptance result. An accepted, not-yet-dispatched request could
therefore be reported as rejected, followed by premature client re-enabling.
ApSiteSurvey now returns actual enqueue success, and a pending flag prevents
queries from interpreting the old cache as a completed scan before dispatch.
Queue refusal is explicitly rejected. Regression tests execute the production
ApSiteSurvey with deferred dispatch and queue failure, in addition to the binary
adapter tests. This is a demonstrated code defect, not yet proof of the cause of
the user's repeated scan refusals.

Diagnostic additions report ioctl errno, ABI length mismatch, and driver refusal
conditions (scan busy, auto-connect running, interrupt readiness and MLME state).
A successful build of this follow-up still requires hardware confirmation; if
refusals remain, these diagnostics distinguish them without another blind patch.

## Cold-start data-path failure and ordered client start

Hardware report for de34be7: boot on the correct channel 7 associated immediately,
but gateway ping failed and the gateway ARP entry had flags 0x0. Bridge ports were
forwarding, filter policies ACCEPT, and bridge netfilter disabled. Disabling the
worker alone was not demonstrated to restore service; applying unchanged web
settings had no effect, while manually restarting wireless restored gateway ping
4/4 and complete ARP (0x2). Do not describe this as evidence that disabling the
worker fixed it. The empty stainfo table is inconclusive because the driver's
show path filters APCLI entries; connStatus output uses debug macros.

Source review shows init_bridge opens a temporary ra0 for pseudo-interface
creation, starts APCLI, then closes ra0 and writes the final profile. This allows
association and the new worker to start before bootstrap teardown is finished.
Manual restart instead stops interfaces, writes the final profile, then opens
APCLI. For the opt-in YK-L1 bridge/client-only mode, defer APCLI until br0 is up,
ra0 is down, and final config is written. Opening the last remaining client after
bootstrap teardown also uses the normal driver open/reinitialization path. Do
not bring ra0 back up to implement this change, add NAT, or alter IPv6/USB.
Other profiles retain their original order. The actual init_bridge function is
executed in a regression harness to assert this ordering and exactly one client
start for client-only, ordinary AP mode and radio-off cases; net_lan.c is also
syntax-checked with real project/switch headers.

The worker now records disabled/inactive/enabled transitions instead of leaving
an old link-up status after feature disable. It still does not probe the gateway
or treat association as proof of usable forwarding. This startup-order change
is not hardware validated: do not label its firmware known-good until cold boot,
wrong-stored-channel recovery, downstream IPv4 and public IPv6 pass on hardware.
The user's currently working router must not be changed remotely by build jobs.

## Confirmed ioctl marshalling defect after channel-change failure

On cea2e43d6 hardware, with the worker explicitly enabled and a previously healthy
link, channel-loss recovery repeatedly returned `scan-abi-length expected=55
actual=0` and the gateway was unreachable. The actual rtsoc 2.7 AP ioctl entry
allocates an uninitialized local rt_wrq and copies pointer and length from the
userspace iwreq, but did not copy flags. The binary survey selector 0x594b was
therefore lost before reaching RTMPIoctlGetSiteSurvey. When the selector does not
match, the legacy text path rejects a 55-byte buffer and sets length to zero.
This accounts for the observed result without reaching the binary scan-start
branch; changing MLME timing cannot repair that marshalling error.

Copy u.data.flags at the real ioctl entry. A new regression executes the exact
production marshalling statements using Linux iwreq and a poisoned destination,
checking the recovery selector and ordinary flags. It was run before the fix and
failed; after the fix it passes. The existing production binary-survey adapter
harness now also traverses those extracted marshalling statements before scan
acceptance. This closes the missing wrapper layer in the earlier tests.
Hardware scanning/reconnection and downstream forwarding must still be retested;
the boot-first-start anomaly is a separate unresolved acceptance criterion.


## Data-path health and Web Apply handoff revision

A nonzero SIOCGIWAP result is now diagnostic association state, not sufficient
health evidence. Tests execute the actual worker with a permanently nonzero
BSSID but three failed ARP probes and require a scan/restart request. They also
cover healthy ARP, intermittent loss, unavailable probing, hold across worker
replacement, and user channel changes during scan. ARP packet validation and the
actual bounded socket receive routine are separately executed with outgoing,
truncated, wrong sender/target and unrelated packet streams; none can satisfy a
probe or prolong it indefinitely. No ARP table flushes, firewall changes or public
reachability dependencies are introduced.

Recovery no longer claims an iwpriv parameter reset equals Web Apply. The new
handoff explicitly uses the same rc notification as httpd. Temporary profile
selection preserves the configured preferred BSSID even when selecting a fallback;
manual SSID/preference/channel/security changes invalidate the old plan. A successful
handoff is not proof of usable data: the replacement worker checks fresh gateway
ARP. IPv4 downstream and public IPv6 remain separate hardware acceptance checks.

## Quiet status reporting after successful hardware channel recovery

User reports automatic reconnect now works on a9e04ce47. Their hardware log shows
beacon-loss/link-down at 04:30:48, third completed scan selecting channel 13 at
04:31:38, actual rc radio restart, association at 04:31:42, and sustained fresh
gateway reachability thereafter. This confirms that recovery path, not independent
acceptance of all downstream IPv4/IPv6 cases. The new complaint is repeated healthy
syslog lines every minute, not failed reconnect.

Separate write_status() from event(): the 60-second status heartbeat updates only
/tmp/ykl1-recovery.status. Syslog records the first fresh gateway confirmation and
subsequent health transitions (three consecutive timeouts, probe unavailable,
recovery), while single missed replies do not generate paired failure/recovery
noise. Discrete startup, enable/disable, scan, apply and error events remain logged.
No detection thresholds, ARP traffic, scan/selection logic, restart path, temporary
profile format, IPv6 or bridge settings change in this logging-only revision.

Regression scenarios execute one hour of healthy operation and one hour with
alternating probe timeouts/replies: at least 60 status refreshes, one gateway
success log, no unreachable log, no scan/restart. A separate test executes actual
status/event functions and reads the refreshed status contents, asserting 100
heartbeats write current details without a single syslog entry; scanning still
logs. Existing failure/recovery scenarios remain in the same worker harness.

## Boot grace reduction and stale-probe expiry (follow-up after quiet-status)

The worker previously allowed a fixed 45-second grace before any action and kept
a positive gateway probe valid for the full 15-second grid after the association
disappeared. Two bounded changes, both RAM-only and without new NVRAM keys:

1. `YK_BOOT_GRACE_SECS` (30) replaces the two hardcoded 45-second values
   (initial policy deadline and the re-enable probe warmup). A fixed-channel
   join that associates within the window never triggers a scan, exactly as
   before; a link still absent after the window goes straight to the directed
   scan, so a stale stored channel reconnects ~15-20 seconds earlier overall.
   Documented stable-mode joins that complete inside the window are never
   interrupted; a slower join pays at most one bounded scan+restart under the
   existing 120-second RAM hold and capped backoff.
2. `YK_STALE_PROBE_SECS` (5): while the association is absent, a positive
   probe result is re-checked within one poll instead of sitting out the
   15-second grid, so a deauth/MAC kick is not masked by the last good answer.
   Negative results and a still-associating client keep the ordinary grid; a
   transient association blip shorter than the debounce never scans, and a
   probe that still succeeds proves data actually flows, so a reporting flap
   cannot restart a healthy link.

Deterministic harness scenarios added in `tests/fixtures/yk-l1-recovery/runtime.c`:
late join at 25 s must not scan; never-associated must start its first scan by
40 s; a 10 s association blip must not scan; a permanent kick after a good
probe must start its scan within 65-82 s. The 40 s and 82 s bounds fail against
the pre-change worker (45 s / 85 s) and pass with it, so the scenarios are
discriminating, not decorative. All 50 host tests pass; MIPS build and image
inspection run in CI; no hardware validation has been performed for these two
timing changes.

Scope note: this covers the wireless access layer only (channel changes, kicks,
identity rotation, discovery suppression). No tunnel/protocol-layer blocking
bypass exists or was requested; see `uplink-bypass-inventory.md` for the full
restriction-by-restriction inventory and honest status of each mechanism.
