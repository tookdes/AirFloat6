# AirFloat6 阶段 C：RemoteIO 与真实 AP2 音频验证

当前代码和主机测试已落地，真机配对、播放与中断恢复以每次实际运行证据为准。
`/info`、配置成功和连接日志不算播放通过。延迟是基于时间戳和硬件属性的估算，
尚未做声学校准，不能据此宣布多房间同步已通过。

阶段 B 的已验证源码基线独立保存在提交 `d9a9c96`，C 改动保留在其上。

## 构建

```sh
python3 Tests/AP2Port/test_host.py
python3 scripts/ap2/build_stage_b.py --build-dir build/stage-c-build
python3 scripts/ap2/build_stage_b_probes.py build/stage-c-build
python3 scripts/ap2/audit_stage_b.py build/stage-c-build
```

平台头文件和构建脚本进入输入摘要；从 B 切到 C 时，仅重建 Shairport 不足以
满足旧依赖的成功记录校验。首次使用新的输出目录完整构建。之后按审计列出的
组件重建，并重建 probes；不要手改 receipts 绕过过期检查。源码版本没有变化。
所有目标程序保持 ARMv7 / 最低 iOS 6.0 / PIE，禁止桌面 HAL 符号。

## 真机运行

```sh
python3 scripts/ap2/run_stage_c_device.py --host 192.168.1.28 \
  --build-dir build/stage-c-build --duration 300
```

SSH 可用 `--control-socket` 复用已认证连接；密码不写入文件。RTSP 地址与 SSH
别名或转发地址不同则指定 `--receiver-host`。默认诊断端口为 7000，不会杀掉
既有端口占用者。NQPTP 仍需取得 319/320 的 IPv4/IPv6 独占绑定。

接收器上线后，从 Mac 或另一台 iPhone 选择 **AirFloat6 AP2 Test**，播放至少
20–30 秒音乐。确认手机扬声器出声、没有严重失真/掉音，并锁屏确认仍在播放。
终端按 Enter 可立即结束，不要求播满上限。`--duration` 为 30–600 秒的安全
截止时间；设备看门狗支持最多 900 秒，NQPTP 比接收器多留 15 秒清理时间。
SSH 失联时设备进程仍有自己的截止时间。

本次只创建临时 non-KeepAlive launchd 任务，receiver 以 `mobile` 运行。
NQPTP 在绑定后降为 `mobile`。清理按 receiver → NQPTP 执行，卸载失败会保留
`cleanup_required`，不再忽略错误并宣称成功。

## 音频后端与实际证据

- 音频会话有独立运行中的 CFRunLoop，处理系统中断和路由变化。
- 渲染回调只尝试取得缓冲锁；竞争时填零并计数，不等待生产线程；回调不分配、
  不访问文件、不调用 AudioSession/CF 属性 API。
- 第一次部分写入即可启动 RemoteIO，生产端等待有界；FLUSH/中断使旧写入失效。
  FLUSH 先停止/Reset 音频单元，避免已提交给硬件的旧片段继续排队。
- 输出限定为双声道 S16_LE，44.1/48 kHz；切换采样率时停止、重配并清空缓冲。
  不支持的 AirPlay/Bluetooth 输出路由会拒绝播放，不能用零延迟假装测量有效。
- `delay()` 返回队列、最新有效渲染时间戳和硬件输出延迟的估算；无时间戳、中断、
  未知延迟或过期时间戳会返回错误。声学误差和转换延迟仍需实测校准。
- `AF6_STATUS_PATH` 输出原子替换的 JSON 状态文件，所有文件操作在非实时线程。
  `audio-status.jsonl` 留存带 run_id、UID、真实渲染进度、CPU 用时、错误及 PTP
  主时钟样本的快照。实际配对密钥建立、认证解密成功、FFmpeg 解码成功各自记数，
  不记录密钥或配对材料。预填静音与定时音频用每帧标签区分。

## 门禁

运行结束后，人工只按实际观察填写打印目录中的 `observations.json` 四个字段。
然后运行：

```sh
python3 scripts/ap2/evaluate_stage_c_gate.py <证据目录> --output <证据目录>/gate.json
```

通过必须同时具备：本次完整采集和清理、主机审计/上传摘要一致、`mobile` RemoteIO、
同一连接的密钥建立/认证解密/真实解码、至少 10 秒定时音频渲染进度、新鲜且持续
更新的 PTP 样本，以及本次四项人工确认。经典解码、只有连接日志、只有配置、
静音回调、缺失/过期证据或清理失败均不能通过。

退出码为 0 passed、1 failed、2 pending；`multiroom_verified` 始终保持 false。
中断/耳机插拔、两种采样率、现代 iOS 与 macOS 分别推流、长时间运行及多房间
测量仍要分别记录，不用一次听音结果替代这些检查。

## 编解码与性能边界

FFmpeg 的 AAC 解码器本身包含 AAC-ELD profile 路径；`aac_eld` 不是这里需要另启用
的独立解码器名称。真实发送端若使用未裁剪保留的 PCM 格式，按实际协商和解码
错误扩充，不能仅靠播放器可连接作判断。CoreVideo/CoreMedia 仍是系统依赖的
非阻塞裁剪项；保留固定依赖版本和当前纯 C 加密配置，先用实际 CPU 增量与握手
表现确定是否有瓶颈。
