# AirFloat6 AP2 阶段 A 真机通过记录 — 2026-11-28（Asia/Shanghai）

## 当前状态：阶段 A 已通过（`can_start_stage_b: true`）

已在真实越狱设备上完成全部机器探测与人工观测确认，阶段 A 门禁评估结果为 **`passed`**（`failures: []`、`pending: []`），正式授权进入阶段 B（NQPTP 1.2.9 与 Shairport Sync 5.6.3 的 ARMv7 / iOS 6.0 交叉编译与移植）。

## 真机验证概况

- **设备身份**：`iPhone5,2` / iOS `6.1.4`（Darwin kernel `13.0.0`，`mobile` UID `501`）
- **Run ID**：`20261128T071429Z-1faf1d`
- **诊断包**：`com.tren.airfloat.ap2-probe_0.1.0_iphoneos-arm.deb`
  - Package SHA-256：`e3c62736846b9994dd46a099b3745b4122499497b2dc7d769d51f6e2e771f335`
  - Installed Binary SHA-256：`d7ad8fcdf9bd6e784bfbbc01dc8bc93af2b1223a853576082b45fdbffceb6d09`
- **本地证据目录**（位于忽略的 `build/` 下）：`build/ap2-probe-device/20261128T071429Z-1faf1d/`

## 机器探测结果（7/7 通过）

| 门禁检查项 | 结果 | 实测指标 |
| :--- | :--- | :--- |
| `device_run_identity` | 通过 | 二进制摘要与审计包完全一致 |
| `target_is_ios6_iphone5_mobile` | 通过 | `iPhone5,2` / iOS `6.1.4` / UID `501` |
| `ports-root` | 通过 | UDP 319/320 IPv4 & IPv6 均独占绑定成功（`errno: 0`） |
| `ports-drop-mobile` | 通过 | `uid 0 → 501` 降权后继续持有 319/320 端口（`drop_errno: 0`） |
| `cross_process_monotonic_clock_and_recovery` | 通过 | `mach_absolute_time`，读取 5,730 次快照，最大年龄 2.34 ms，未完成写入拒绝、写进程重启恢复、残留对象保护与清理均通过 |
| `launchd_mobile_audio_44100` | 通过 | 播满 180 秒，7,942,144 帧，0 中断，0 路由切换，扬声器输出，延迟 4.38 ms，`valid_render_host_time: true` |
| `launchd_mobile_audio_48000` | 通过 | 播满 180 秒，8,638,464 帧，0 中断，0 路由切换，扬声器输出，延迟 4.02 ms，`valid_render_host_time: true` |

## 人工观测确认（4/4 确认）

- `audible_44100`: `true`
- `audible_48000`: `true`
- `locked_during_audio`: `true`
- `airfloat_ui_closed_during_audio`: `true`

## 阶段 B 固定基线

- **NQPTP 1.2.9**：`ab8fb67483411640fd7f1e193889482f2421c37c`
- **Shairport Sync 5.6.3**：`7ce90d89529dd760488f20592a7cbff626672f6c`
- **目标架构与系统**：`armv7`，`LC_VERSION_MIN_IPHONEOS = 6.0`，仅依赖系统库/Framework，不引入 `clock_gettime` / 外部原子 / 新栈探测等 iOS 6 缺失符号。
