# AirFloat6 AP2 常驻服务原型

独立包 `com.tren.airfloat.ap2-service`，版本 `0.1.0-3`。接收名称 **iPhone 5**。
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

升级已安装的常驻服务时，提供当前版本的原包作为回滚包，例如从 `0.1.0-1` 升级：

```sh
python3 scripts/ap2/deploy_service.py --host <可信设备地址> \
  --receiver-name 'AirFloat6 AP2' \
  --rollback-service-package build/ap2-service/com.tren.airfloat.ap2-service_0.1.0-1_iphoneos-arm.deb
```

可以用 `--control-socket` 复用已认证的 SSH 连接。密码不写入配置或脚本。
`--receiver-name` 校验配置中实际接收名称，不修改配置；升级沿用旧名称时填写旧名称。
更改 `name` 前应把当前 `/info` 的设备 ID 转为整数写入 `general.airplay_device_id`（int64），
避免上游按名称重新派生身份。本机已完成此迁移，名称为 `iPhone 5`。
移除旧 App 必须显式给 `--remove-classic-app`；包声明与旧 App 冲突，避免两个引擎并行。
部署会备份实际 App 目录、偏好及配置，验证上传与已安装二进制摘要，再进行真实的
进程重启和 launchd 重载检查。首次安装失败时自动恢复旧 App；升级失败时恢复原常驻包
及配置，并检查其是否重新就绪。回滚包必须匹配设备已安装版本。未归包管理的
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
iPhone 15 Pro / iOS 17.4 已由用户确认可播放；随后发现退出后 Mac 无法播放，且出现过
一次验证码提示。现场记录显示后续 Mac 已认证但没有音频，旧实时接收线程错误空转。
`0.1.0-2` 为实时/控制 UDP、缓冲 TCP 和事件 accept 加入有界取消等待及错误退出，
修复 TCP 清理宏配对，并保留不含配对材料的阶段标记。该版前两次播放正常，第三次 iPhone
出现“进度和控制正常但无声”；用户确认本轮没有验证码。实际 PCM 非零、软件未静音、
系统硬件音量 100%、Speaker 路由有效，范围缩小至输出单元/音频会话。
真机发现 iOS 6 的 `poll()` 会漏报零长度 UDP 包，等待实现采用 `select()`；
实际 iPhone5,2 / 6.1.4 已通过 UDP/TCP 收发、EOF、超时、关闭描述符和 40 次有界取消清理检查。
`0.1.0-3` 在会话结束后释放 RemoteIO，下次重建、重新激活会话，并明确更新回调静音标志；
状态增加实例计数和有限 PCM 幅度探针。主机通过 44.1/48/44.1 及相同采样率重连回归。
改名时显式保留原设备 ID；新增 `--receiver-name` 用于验证实际名称，配置仍以 conffile 保留。
新版已由用户按 iPhone→Mac→iPhone 复测，反馈“好像可以了”；第三路非零 PCM 持续观测
超过 66 秒，实例确实重建，接收器进程未重启。记录为基本切换暂时恢复，长期稳定性继续观察。
中断、路由切换、长时间运行、声学延迟校准及多房间同步也仍需各自实测。
开机启动项已安装，实际整机重启尚未测试；本次验证的是 launchd 卸载/加载和进程恢复。
