# AirFloat6 Stage B: ARMv7 / iOS 6

This document records the Stage B build baseline (`d9a9c96`), which used a silent
dummy backend. The current port also includes iOS 6 RemoteIO; see
[`stage-c-runbook.md`](../../docs/ap2/stage-c-runbook.md). The separately installed
headless prototype is documented in [`Services/AP2/README.md`](../../Services/AP2/README.md).
Mac playback and lock-screen playback, iPhone 15 Pro / iOS 17.4 playback and basic
iPhone → Mac → iPhone handoff have been observed. The full sender compatibility matrix,
long-duration stability and multi-room synchronization remain unverified. Core build scripts do not replace the app.

## Inputs and tools

`sources.lock.json` records each exact version, download URL, archive SHA-256,
license summary and the two upstream commit IDs. Existing checkouts under
`build/stage-b/src` are left untouched. Archives are verified before extracting
fresh disposable sources under `<build-dir>/work`; patches are then applied.
Builds never silently select another version.

Target: ARMv7, iPhoneOS 10.3 SDK, minimum iOS 6.0, C99, system Darwin APIs.
Use the existing Xcode/Theos installation. The scripts use `xcrun clang`, the
classic Apple linker, Theos's `libgcc_s.1.tbd`, and `ldid` ad-hoc signing.
Override `THEOS` or `IOS6_SDK` if needed. Paths should not contain spaces.
Python 3.12+ is required for safe tar extraction. Host tools are `autoconf`,
`automake`, GNU `libtool`, `pkg-config`, CMake and Ninja. On this Mac the missing
host tools were installed with Homebrew; no Homebrew **target libraries** are used.
Host compiler/tool versions and important SDK stub hashes are saved in
`build-environment.json`.

## Build and audit

Run from the repository root:

```sh
python3 Tests/AP2Port/test_host.py
python3 scripts/ap2/build_stage_b.py --build-dir build/stage-b-clean
python3 scripts/ap2/build_stage_b_probes.py build/stage-b-clean
python3 scripts/ap2/audit_stage_b.py build/stage-b-clean
```

For a component-only rebuild append its name, e.g. `nqptp`. Dependencies must
already exist in that output directory. The default build directory is
`build/stage-b`. A new output directory can reuse the verified archive cache
there; it does not reuse compiled objects.

Artifacts and evidence:

- `bin/`: signed NQPTP, Shairport Sync and four diagnostic tools, including socket cancellation checks.
- `sysroot/`: target headers and static archives, isolated from host pkg-config.
- `logs/`: exact configure/build/install commands and retained warnings.
- `receipts/`: source/patch/header/recipe hashes and successful output hashes.
  Rebuilds invalidate a receipt before starting. Audits reject stale receipts.
- `licenses/`: copied upstream notices, including bundled components.
- `audit/`: per-object load commands, unresolved symbols, executable dependencies,
  and the host audit report. It checks ARMv7, iOS 6.0 on every archive member,
  PIE executables, known unavailable symbols and an allowlist of system libraries.

The host audit's `device_load: pending` describes the scope of that report.
Device evidence is recorded separately and must match the current binary hashes.
SDK stub warnings about Simulator metadata and the deprecated classic linker
remain in the logs; they are not suppressed or counted as device evidence.

## Device checks

```sh
python3 scripts/ap2/run_stage_b_device.py --host <trusted-device-address> \
  --build-dir build/stage-b-clean
```

An existing authenticated SSH connection can be reused with `--control-socket`.
The runner uses trusted host keys and explicitly enables SSH RSA for old OpenSSH;
it does not save passwords. Set `--receiver-host` separately when an SSH alias or
tunnel differs from the address reachable for RTSP. `--receiver-port` defaults
to 17001; use a free port. It does not terminate an existing port owner.

The runner verifies an iOS 6 iPhone 5 identity before copying files, checks upload
hashes, runs version and dependency exercises as `mobile`, then loads temporary
non-KeepAlive launchd jobs. NQPTP starts as root, binds both families on UDP
319/320 exclusively, and irreversibly drops to `mobile` before handling messages
or creating shared memory. Two `mobile` clients exercise the real `smi11` control
and mapping paths. The receiver then starts as `mobile`, with explicit
`service_type = "airplay2"`, a unique diagnostic name and shared-memory name,
and the dummy backend. A bounded RTSP `/info` request checks that receiver's
identity and parses its binary plist. It briefly advertises diagnostic Bonjour
services but never renders audio.

Jobs have their own process deadline (NQPTP 25 seconds, receiver 15 seconds),
including SSH loss. Only this run's jobs are unloaded, receiver first. Shared
memory removal is checked afterwards as `mobile`. Evidence remains under
`<build-dir>/device/<run-id>` and a matching private directory on the device.
No `.deb`, boot-time service, app replacement or UI change is installed.

## Port decisions

- Keep the original mbedTLS 3.6.7 choice. Its newer monotonic millisecond helper
  also needs a Mach implementation. Shairport's AP2 PSI UUID code contains an
  unconditional OpenSSL MD5 call; the patch uses mbedTLS MD5 with identical input.
- Use Stage A's overflow-safe quotient/remainder Mach conversion in both cores.
  Wall time (`gettimeofday`) is only for debug logs. On iOS 6, each successful
  `recvmsg` gets a user-space Mach timestamp; no realtime receive stamp is mixed
  into PTP calculations.
- Preserve identical upstream `smi11` headers in both cores. The real interface
  is not the Stage A diagnostic snapshot format. Its concurrent update/restart
  behavior under active PTP traffic still belongs to the synchronization work.
- Supply only the omitted BSD `IFT_ETHER` constant used for clock-ID selection;
  omit the unused desktop CoreServices include.
- Replace libgcrypt's unsupported `__thread` context with a pthread key, once
  initialization and destructor. A 16-thread creation/join exercise verifies
  fresh per-thread state and isolation. This is not a FIPS certification claim.
- Disable probes for `memset_s`, `clock_gettime`, `getentropy`, and other newer
  functions that a modern SDK might link even though iOS 6 lacks them. Sodium
  keeps its upstream secure zeroing fallback. Randomness uses the libraries'
  system entropy paths, exercised as `mobile`.
- Build only libplist's C API and libconfig's C library; skip their optional
  C++ wrappers and documentation. Skip upstream libgcrypt test executables that
  themselves require native `__thread`; the target probe checks the port instead.
- Use static pkg-config linkage (including private dependencies); force the
  C-only Shairport configuration to link with the C driver. No libc++ dependency.
- FFmpeg enables AAC, ALAC and PCM S16BE decoders, AAC parser, AAC/MOV demuxers,
  file protocol and swresample. Video, programs, network, external libraries and
  device outputs are disabled. PIC preserves PIE on the final executables.
  Decoder registration and resampling have been exercised; decoding real sender
  streams remains a separate check.
- Replace metadata's `unlinkat` with a bounded full-path `unlink` without changing
  process-wide current directory.
- Implement the iOS 6 RemoteIO backend (`af6_remoteio.h`, `af6_ringbuf.h`) inside
  `audio_coreaudio.c` under `CONFIG_AIRFLOAT_IOS6`, using a dedicated `CFRunLoop`
  audio-session thread, non-blocking `trylock` render callback, and Mach-clock
  delay estimation.
- Wrap blocking UDP/TCP receive and accept paths (`af6_socket.h`) in `rtp.c`,
  `utilities/buffered_read.c`, and `ap2_event_receiver.c` with 100 ms `poll` +
  `pthread_testcancel()` loops and fatal-error exits, and add a pause
  cancellation/sleep point in `ap2_buffered_audio_processor.c` to prevent
  teardown hangs and spin loops during sender handoff.

Next work: full sender-handoff regression (iPhone ↔ Mac), active PTP/restart
testing, acoustic latency calibration, then multi-room synchronization and
service/UI integration. `/info`, version output and a silent sink cannot pass
those milestones.
