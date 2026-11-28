# AirPlay 2 Stage A probe — not a receiver

This tool implements the feasibility gate preceding the AP2 port. It does not
advertise Bonjour services, implement AP2, alter the existing AirFloat package,
or install a boot-time job. Installing its `.deb` does **not** start audio.

## Build and host checks

From the repository root:

```sh
scripts/ap2/test_host.sh
scripts/ap2/build_probe.sh
```

The build uses the project's Theos installation and iPhoneOS 10.3 SDK with an
ARMv7 / iOS 6.0 deployment target. Package validation checks the actual `ar`
members, permits gzip/lzma rather than xz, and allows exactly one executable and
no maintainer scripts. Build/dependency/symbol audits are stored in the ignored
`build/ap2-probe-validation` directory. SDK stub warnings are retained, not
presented as a successful device test.

## Explicitly selected device

The initial target is a jailbroken iPhone 5 (`iPhone5,1` / `iPhone5,2`) running
6.x. Set up trusted SSH access to its current address first; the runner requires
an already trusted host key and does not save passwords or bypass host checking.
For USB SSH, start the user's normal forwarding tool and use `--host localhost
--ssh-port <forwarded-port>` with the forwarded endpoint's trusted host key.

```sh
python3 scripts/ap2/run_device.py --host <device-address>
```

The runner:

1. Reads the device identity **before** installation; refuses another model/OS.
2. Audits and installs only `com.tren.airfloat.ap2-probe`, with a distinct package
   identity. Compares the installed executable's SHA-256 with the package.
3. Records available port information without killing other services. Checks
   exclusive IPv4 and IPv6 binding on UDP 319/320, then checks root-to-mobile
   privilege dropping while those sockets remain open.
4. Runs the shared-memory clock test as `mobile`, including fresh child mappings,
   killing **only its own writer child** during an incomplete write, recovery by
   a new writer, protection against truncating a pre-existing object, and cleanup.
5. Starts two **temporary**, non-KeepAlive launchd jobs as `mobile`. Each plays a
   precomputed, 3%-amplitude 440 Hz tone for 180 seconds at 44.1/48 kHz. System
   volume is not changed. Use a comfortable output volume before running. The
   callback does no allocation, file access, Objective-C calls or blocking.
6. Collects actual rendering progress, AudioUnit host timestamps, output route,
   output latency, interruptions and bounded status files. Unloads only its own
   temporary jobs, including on failures. The probe also exits on its own deadline.

During both audio runs, listen for the tone, lock the phone and close the
AirFloat interface. The host cannot infer audible output or lock state from a
successful AudioUnit call. Those observations must be recorded by a human.
No old AirFloat process is automatically killed or reconfigured.

Reports are kept in a unique local directory printed by the runner and a
corresponding device directory beneath `/var/mobile/Library/AirFloat`. Files
are private. Diagnostic payload stays installed for reruns; it does not run on
boot. It can later be removed with `dpkg -r com.tren.airfloat.ap2-probe`.

## Human observations and gate

The runner writes an `observations.json` with `null` values. After actually
observing **that run**, the human tester may change the four observation fields
to `true`. Keep the matching `run_id`; do not reuse observations from another run.
Then evaluate the directory printed by the runner:

```sh
python3 scripts/ap2/evaluate_gate.py <report-directory> --output <report-directory>/gate.json
```

Exit codes: `0` passed, `1` failed evidence, `2` pending evidence. Missing reports,
a host-only run, root-only audio, a short audio run, an incomplete write accepted
as valid, Bluetooth/AirPlay output, or unconfirmed human observations cannot
pass this gate. A missing/unreachable device is **pending**, not proof that an
iOS 6 port is impossible.

If SSH becomes unreachable during audio, the tool still has a maximum duration.
The runner reports `cleanup_required` if it cannot unload a job. Reconnect and
unload only the exact probe plist recorded for that run; do not unload system
services. No permanent launchd plist is installed by this package.

A Stage A pass authorizes proceeding to cross-compilation and receiver work;
it is **not** an AP2 or multi-room test. The shared-memory diagnostic is its own
small atomic snapshot format, not a claim that the NQPTP interface has been ported.
