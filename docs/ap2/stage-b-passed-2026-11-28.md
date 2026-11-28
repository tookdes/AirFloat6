# AirFloat6 AP2 阶段 B 通过记录 — 2026-11-28（Asia/Shanghai）

阶段 B 的范围是**可重复的 ARMv7 / iOS 6.0 构建，以及真机加载和初始化**。
本次已通过，可以进入阶段 C。**尚未通过 AP2 配对、加密音频播放、RemoteIO
接收输出或多房间同步验收。** 当前 Shairport 使用无声的 `dummy` 后端。

## 固定输入

沿用已通过的 [阶段 A 真机记录](stage-a-passed-2026-11-28.md)。
两个核心提交未更换：

- NQPTP 1.2.9：`ab8fb67483411640fd7f1e193889482f2421c37c`。
- Shairport Sync 5.6.3：`7ce90d89529dd760488f20592a7cbff626672f6c`。
- TLS 后端保持原计划的 mbedTLS 3.6.7；未改用 OpenSSL 或旧工程的 `libcrypto.a`。
- 依赖保持 mbedTLS 3.6.7、libsodium 1.0.22、libgcrypt 1.11.3、libgpg-error 1.61、
  libplist 2.8.1、libconfig 1.8.3、FFmpeg 6.1.6；补充锁定 popt 1.19。

完整下载地址、SHA-256、版本、提交和许可证摘要见
[`sources.lock.json`](../../ports/ios6/sources.lock.json)。mbedTLS 下载摘要同时与
上游发布的 SHA-256 文件核对一致。其余归档的本次下载摘要已锁定，未声称全部
完成发布者签名验证。构建时会重新验证归档摘要。

## 对原移植摸底的修正

1. **NQPTP 不止两处时钟替换。** SDK 缺少 `net/if_types.h`；还需四个 socket
   绑定后的不可逆降权、共享内存同 UID 与权限、旧系统收包时基，以及失败 socket
   的关闭处理。共享接口保持两个核心完全相同的 `smi11`，未以阶段 A 的自定义
   快照格式冒充上游接口。共享对象权限收紧为 `0600`。
2. **依赖自身也调用新系统 API。** mbedTLS 的单调毫秒计时需适配 Mach；现代
   SDK 能链接的 `memset_s` 在 iOS 6 不存在，须禁止误探测并保留 sodium 的安全
   清零回退。libgcrypt 的 `__thread` 在此目标不可用，已适配 pthread key，
   保留每线程初始值、隔离和析构；未降级依赖版本。
3. **Shairport 的 mbedTLS AP2 分支并非直接可编译。** PSI UUID 派生有一段
   无条件 OpenSSL MD5 调用，已补上等价 mbedTLS 路径；另去除不需要的桌面
   CoreServices 头文件，适配元数据中的 `unlinkat`。
4. **静态链接需包含私有依赖。** pkg-config 使用隔离的目标目录和 `--static`，
   带入 libgpg-error、iconv 等依赖。ARMv7 使用系统 `libgcc_s.1`；移除自动
   带入的未使用 C++ 运行库；FFmpeg 使用 PIC，使最终程序保留 PIE。

补丁位于 [`ports/ios6/patches`](../../ports/ios6/patches/)，不会修改原先检出的
`build/stage-b/src/`，也未修改现有 AirFloat 界面和经典接收引擎。

## 构建及主机检查

- 从新的 `build/stage-b-clean/` 输出目录完整重建 10 个组件成功；复用的仅是
  经 SHA-256 验证的源码归档，没有复用前一轮编译对象。
- 15 个静态归档及 5 个可执行文件通过 ARMv7 / iOS 6.0 审计；逐个归档成员检查
  最低系统版本，最终程序具有 PIE 标志，无 Homebrew 或其他第三方动态库。
- 未发现已列入审计的缺失时钟、外部原子、新栈探测、现代熵源、`memset_s`
  等符号。此符号检查与真机运行证据配合使用，不声称覆盖所有潜在运行分支。
- Mach 转换边界及溢出测试通过；有界子进程的成功、失败、超时、取消路径通过，
  均启用 AddressSanitizer / UndefinedBehaviorSanitizer。
- SDK stub 的 Simulator 元数据警告、classic linker 弃用警告保留在完整日志中。

构建环境为 Apple Clang 17.0.0、原有 Theos / iPhoneOS 10.3 SDK，部署目标 6.0。
准确工具版本、关键 stub 摘要、构建参数、源码补丁摘要及产物摘要保存在输出目录。
每次构建先作废成功记录；审计会拒绝构建失败后遗留的旧产物或变更后的输入。

## 真机证据

- 设备：`iPhone5,2` / iOS `6.1.4` / `mobile` UID、GID `501`。
- 最终 Run ID：`20261128T074544Z-1e68f3`（北京时间 2026-11-28 15:45）。
- 本地证据：`build/stage-b-clean/device/20261128T074544Z-1e68f3/`。
- 主机审计：`build/stage-b-clean/audit/report.json`，`host_audit: passed`。
  该文件的 `device_load: pending` 表示它仅报告主机审计；真机结果独立保存在上述
  run 的 `report.json`，其 `status: passed`，10 项检查全部为 `true`。

| 检查 | 实际结果 |
| --- | --- |
| 两个核心加载 | `mobile` 用户分别成功执行版本命令；Shairport 报告 `5.6.3-AirPlay2-smi11-mbedTLS-dns_sd-dummy-metadata` |
| 静态依赖执行 | mbedTLS、sodium、gcrypt 的系统熵源、哈希、签名验签，配置与 plist 解析、FFmpeg 解码器注册和 44.1 → 48 kHz 重采样通过 |
| 线程局部状态 | libgcrypt 的 16 次线程创建/退出及线程间状态隔离通过 |
| NQPTP 权限 | root 独占绑定 UDP 319/320 的 IPv4/IPv6 socket 后，降为 UID/GID 501，继续工作 |
| 真正的共享接口 | 两个 `mobile` 客户端经 UDP 控制消息创建并映射 `smi11`；对象 owner 501、权限 0600，两份空闲时钟记录一致 |
| Shairport 初始化 | 配置明确指定 `airplay2`，成功找到 NQPTP，以 `mobile` 运行并使用 `dummy` 输出 |
| RTSP 信息请求 | 诊断端口 17001 返回 `/info` 200 响应，二进制 plist 可解析，名称、deviceID 与 features 对应该临时实例 |
| 清理 | 先卸载接收器再卸载 NQPTP；两个诊断客户端及接收器的三个共享内存对象均确认已删除 |

目标二进制上传后重新读取并验证 SHA-256：

```text
nqptp
8e32f5a184ecdb33c27af8084b40c197ad9df716075d8034565acbe17a55ba5b
shairport-sync
f749b660ae93893dbca52a3271f92f19e6af623f331c3d58e90d90e6326ea1a8
```

NQPTP 的空闲时钟测试没有 PTP master；`/info` 请求也没有执行配对、解密或播放。
报告因此明确保留 `airplay2_verified: false`、`multiroom_verified: false`。
这些结果证明构建与启动里程碑，不证明已成为可用的 AP2 音箱。

## 当前交付及下一步

重跑命令与移植决策见 [`ports/ios6/README.md`](../../ports/ios6/README.md)。
核心构建、产物审计、真机编排和探针均已纳入仓库源码；下载、目标静态库、
签名程序、许可证副本和原始证据位于忽略的 `build` 下。

本次只复制了独立诊断文件，短暂加载有截止时间的 launchd 任务并撤销；没有安装
新 `.deb`、开机常驻服务或覆盖现有 AirFloat。SSH 密码没有写入脚本或记录。

阶段 C 接下来验证 AP2 配对、加密音频解码，再实现 RemoteIO 输出、实测延迟与
活动 PTP 时钟/重启恢复。多房间同步、长时间漂移、常驻服务及界面对接仍需后续验收。
