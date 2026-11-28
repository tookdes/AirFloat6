# AirFloat6

AirPlay audio receiver for legacy **iOS 6** / 32-bit **ARMv7** devices (tested on `iPhone5,2` / iOS `6.1.4`).

This repository is maintained directly on **`master`** (the single main branch; the historical upstream `trenskow/AirFloat` snapshot is preserved separately in `origin/upstream-master`).

## What's in This Repository

### 1. Classic AirPlay (RAOP) App
- Built from `AirFloat/` and integrated `libairfloat/`, targeting **iOS 6.0 / ARMv7** with MRC and programmatic UI (`Makefile` + `control` for Theos packaging).
- Includes extensive protocol, socket, ALAC, and background stability hardening — see [README-iOS6.md](README-iOS6.md).

### 2. AirPlay 2 Port & Standalone Service (In Progress)
- Ports **NQPTP 1.2.9** and **Shairport Sync 5.6.3** (with **mbedTLS 3.6.7**, **libsodium**, **libgcrypt**, **libplist**, **FFmpeg 6.1.6**, and a pure-C iOS 6 **RemoteIO** audio backend) to ARMv7 / iOS 6.0.
- Supervised standalone launchd service package (`com.tren.airfloat.ap2-service`) — see [Services/AP2/README.md](Services/AP2/README.md).
- Build, patch, and audit details — see [ports/ios6/README.md](ports/ios6/README.md).

### Current AirPlay 2 Status
- **Stage A (Device Feasibility Gate)**: Passed on `iPhone5,2` / iOS `6.1.4` ([docs/ap2/stage-a-passed-2026-11-28.md](docs/ap2/stage-a-passed-2026-11-28.md)).
- **Stage B (Clean ARMv7 / iOS 6.0 Build & Load)**: Passed ([docs/ap2/stage-b-passed-2026-11-28.md](docs/ap2/stage-b-passed-2026-11-28.md)).
- **Stage C / Standalone Prototype 0.1.0-3**: Mac playback (including lock-screen playback), iPhone 15 Pro / iOS 17.4 playback, and standalone launchd deployment have been observed ([device record](docs/ap2/standalone-deployed-2026-11-28.md)). After socket teardown and RemoteIO lifecycle fixes, iPhone → Mac → iPhone handoff is provisionally working based on device evidence and user feedback. The receiver is named **iPhone 5**. Multi-room sync, acoustic latency calibration, actual reboot and long-duration stability remain unverified.

## Documentation Index

- [README-iOS6.md](README-iOS6.md) — iOS 6 maintenance goals, classic RAOP stability fixes, and regression checklist
- [ports/ios6/README.md](ports/ios6/README.md) — ARMv7 / iOS 6.0 cross-compilation, patches, and audit pipeline
- [Services/AP2/README.md](Services/AP2/README.md) — Standalone AP2 launchd service (`airfloatd`) build, deployment, and rollback
- [docs/ap2/stage-c-runbook.md](docs/ap2/stage-c-runbook.md) — Live Stage C AirPlay 2 testing runbook

## Original Contributors (AirFloat)

@davhelm
@yfliao
@ataibarkai
@faisalmemon
@JBA474

## License

Copyright (c) 2013, Kristian Trenskow
All rights reserved.

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.
Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
