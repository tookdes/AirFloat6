# AirFloat6 AP2 常驻服务原型

独立包 `com.tren.airfloat.ap2-service`，版本 `0.1.0-1`。接收名称 **AirFloat6 AP2**。
通过 `/Library/LaunchDaemons/com.tren.airfloat.ap2.plist` 配置 RunAtLoad / KeepAlive，
不依赖 App 或诊断进程的限时看门狗。当前为用户明确接受的原型部署，未声称阶段 C
的全部发送端兼容性、同步或稳定性验收完成。

## 运行模型

- `airfloatd` 以 root 启动，只监督自己创建的两个子进程，不解析网络音频或配对输入。
- NQPTP 绑定 UDP 319/320 后按移植补丁降权到 `mobile`。
- Shairport 子进程在 exec 前由监督进程不可逆地降权到 `mobile`，使用 RemoteIO。
- 时钟子进程退出时，先停止接收器，再重新启动两者，防止旧共享内存映射继续使用。
- 子进程失败采用 1–32 秒有界退避；父进程退出由 launchd 再拉起。
- SIGTERM 按接收器 → NQPTP 顺序清理，超时只终止自己的子进程；SIGHUP 重载接收器。
- 根运行状态和锁在 root 所有的 `/var/run/airfloat6`，日志在私有的
  `/var/log/airfloat6/service.log`，日志大小约 1 MiB 后截断。移动用户可写的配置
  目录不承载 root 日志、状态文件或锁。

配置：`/var/mobile/Library/AirFloat/ap2.conf`，`mobile:mobile` / `0600`。
音频状态：`/var/mobile/Library/AirFloat/service-audio.json`。
监督状态：`/var/run/airfloat6/status.json`。
实际接收模式固定 `airplay2`，不会自动回退到 classic。

## 构建与部署

先按 `ports/ios6/README.md` 和 `docs/ap2/stage-c-runbook.md` 构建核心及 probes，
通过 ARMv7 / iOS 6.0 产物审计，再执行：

```sh
python3 scripts/ap2/build_service.py
python3 scripts/ap2/deploy_service.py --host <可信设备地址> --remove-classic-app
```

可以用 `--control-socket` 复用已认证的 SSH 连接。密码不写入配置或脚本。
移除旧 App 必须显式给 `--remove-classic-app`；包声明与旧 App 冲突，避免两个引擎并行。
部署会备份实际 App 目录、偏好及配置，验证上传与已安装二进制摘要，再进行真实的
进程重启和 launchd 重载检查。失败时自动卸载本次服务并恢复旧 App。未归包管理的
旧图标备份会移入备份目录，不直接删除。

输出目录 `build/ap2-service` 包含 `.deb`、源码/依赖归档、包审计及部署证据。
`.deb` 使用 gzip 压缩且包含必要目录条目，适配旧 dpkg。源码归档包含固定上游源码、
本地补丁、构建方法和依赖下载摘要；SDK 和工具链由使用者自行提供。

## 管理与回滚

以下命令在设备上以 root 运行：

```sh
launchctl unload /Library/LaunchDaemons/com.tren.airfloat.ap2.plist
launchctl load /Library/LaunchDaemons/com.tren.airfloat.ap2.plist
```

卸载常驻包：

```sh
dpkg -r com.tren.airfloat.ap2-service
```

配置、偏好、日志及备份会保留。需要恢复旧 App 时，卸载常驻包后安装备份的
`com.tren.airfloat_1.3.2-5_iphoneos-arm.deb`。原始 App 完整目录归档和偏好也已备份，
可恢复未归包管理的图标等文件。不要在常驻包仍启用时重新并行安装经典接收器。

## 当前验证边界

Mac 已实际推送 AAC 48 kHz 的 AP2 缓冲音频，用户确认正常出声、锁屏持续播放。
iPhone 15 Pro / iOS 17.4 尚未完成音频接收验证。此前停止播放后的高 CPU 已发现
一条暂停空转循环并补上休眠/取消点；常驻包包含修补，暂停后的 CPU 复测仍待完成。
中断、路由切换、长时间运行、声学延迟校准及多房间同步也仍需各自实测。
开机启动项已安装，实际整机重启尚未测试；本次验证的是 launchd 卸载/加载和进程恢复。
