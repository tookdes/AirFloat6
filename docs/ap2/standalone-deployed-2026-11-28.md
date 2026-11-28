# AirFloat6 AP2 独立常驻原型部署 — 2026-11-28

按用户最新要求，停止进一步的发送端兼容性测试，先将已能从 Mac 接收并锁屏播放
的原型部署为常驻服务；用户明确允许卸载原 App。此部署请求不等于阶段 C 所有
验收通过，也不把 iPhone 或多房间验证改为通过。

## 结果

- 设备：`iPhone5,2` / iOS `6.1.4`。
- 安装：`com.tren.airfloat.ap2-service`，版本 `0.1.0-1`。
- 名称：**AirFloat6 AP2**；协议端口 7000，NQPTP 使用 319/320 和本机 9000。
- 原包 `com.tren.airfloat` 已卸载，`/Applications/AirFloat.app` 已移除；目录内不属于
  dpkg 的图标备份等残留已移入部署备份，没有直接删除。
- launchd 的 RunAtLoad / KeepAlive 已配置，不使用临时测试的自动截止时间。
- 部署 Run ID：`20261128T083512Z-404219`。
- 证据：`build/ap2-service/deploy/20261128T083512Z-404219/report.json`，`status: passed`。
- 包 SHA-256：`4c12934fbc9359032ce15dfeaeab481dd89682c00fb684c17e5f9c3f69b37bb2`。

八项部署检查全部通过：已安装二进制摘要、独立启动、接收器自动恢复、时钟/接收器
联动恢复、launchd 重载、mobile RemoteIO、开机/KeepAlive 配置、旧 App 移除。
已用主动终止本服务的子进程实测恢复；没有终止系统服务，没有重启或 respring 手机。
实际整机重启测试保留 `false`。

安装过程的旧 dpkg 目录条目问题及旧 App 非包管理残留问题均触发过自动回滚，
失败运行证据保留在相邻部署目录。最终成功运行已重新完成全部检查。

## 备份与交付

- 本机旧 App、原始偏好和旧包：`build/ap2-service/backup/`，偏好和 App 归档为私有文件。
- 手机的初始备份：`/var/mobile/Library/AirFloat/Backup-before-service-20261128/`。
- 最终部署备份：`/var/mobile/Library/AirFloat/ServiceDeploy-20261128T083512Z-404219/`，
  包括实际 App 归档、偏好、旧包、旧 AP2 配置以及非包管理残留。
- 新包及完整源码/依赖归档：`build/ap2-service/`。
- 运行、构建、管理和回滚方法见 [`Services/AP2/README.md`](../../Services/AP2/README.md)。

## 阶段 C 复核与已知限制

阶段 B 源码已独立提交为 `d9a9c96`，没有把当时尚未验证的 C 改动混入基线。
C 复核修正了阻塞渲染锁、无界写入等待、FLUSH 旧尾部写入、中断 run loop 缺失、
看门狗 120 秒上限与默认 180 秒冲突、共享内存检查前缀不匹配和宽松日志门禁。
实际后端的主机硬件替身测试及 ASan/UBSan、20 项门禁回归测试通过。

Mac 真机 Run `20261128T081454Z-21fca2` 证明了同一连接的密钥建立、746 个认证解密
音频包、763,904 解码帧和约 14.2 秒连续有效定时渲染；用户确认正常播放和锁屏播放。
播放窗口 CPU 约为单核 9.3%，零欠载、零缓冲锁竞争。停止后约 41.6 秒出现平均
148.6% CPU，故该运行被保留为有阻塞问题，而非整阶段 passed。暂停循环的休眠和
取消点修补已包含在常驻包，但停止后的 CPU 行为还需复测。

iPhone 15 Pro / iOS 17.4 完成过认证但未完成音频接收。第二次临时测试没有音频会话，
第三次因用户要求“可以先这样，改为常驻”而停止。没有把这些运行算作 iPhone 播放通过。
`airplay2_iphone_sender_verified` 与 `multiroom_verified` 均保持 `false`；声学延迟尚未校准。
