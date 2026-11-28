#!/usr/bin/env python3
"""Run bounded live Stage C AirPlay 2 + iOS 6 RemoteIO verification on iPhone 5."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import plistlib
import re
import secrets
import select
import shlex
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).parent))
from audit_stage_b import audit
from build_stage_b import ROOT
from evaluate_stage_c_gate import evaluate
from run_device import Device
from run_stage_b_device import read_info

STAGE_C_BINARIES = ('nqptp', 'shairport-sync', 'af6-run-bounded', 'af6-nqptp-smoke')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True, help='Explicit iPhone 5 SSH IP/alias')
    parser.add_argument('--ssh-port', type=int, default=22)
    parser.add_argument('--control-socket', help='Optional existing authenticated SSH ControlPath')
    parser.add_argument('--receiver-host', help='Direct device IP for RTSP /info check (defaults to --host)')
    parser.add_argument('--receiver-port', type=int, default=7000)
    parser.add_argument('--name', default='AirFloat6 AP2 Test', help='AirPlay 2 Bonjour display name')
    parser.add_argument('--duration', type=int, default=180,
                        help='Maximum session duration in seconds (press Enter early to stop; 30-600)')
    parser.add_argument('--build-dir', type=Path, default=ROOT / 'build/stage-c-build')
    args = parser.parse_args()

    if (not re.fullmatch(r'[A-Za-z0-9_.:-]+', args.host)
            or not 1 <= args.ssh_port <= 65535
            or not 1024 <= args.receiver_port <= 65535):
        parser.error('Invalid SSH host or port')
    if not 30 <= args.duration <= 600:
        parser.error('--duration must be between 30 and 600 seconds')
    if not 1 <= len(args.name) <= 80 or any(ord(c) < 32 for c in args.name):
        parser.error('--name must have 1-80 characters without control characters')

    base = args.build_dir.resolve()
    audit_result = audit(base)
    if audit_result['errors']:
        parser.error('Host artifact audit failed; rebuild and inspect audit/report.json')

    run_id = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
    out = base / 'stage-c-device' / run_id
    out.mkdir(parents=True, mode=0o700)
    remote = '/var/mobile/Library/AirFloat/StageC-' + run_id
    smi_name = '/af6c-' + run_id[-6:]

    manifest = {
        'schema': 1,
        'milestone': 'C',
        'run_id': run_id,
        'host': args.host,
        'receiver_port': args.receiver_port,
        'receiver_name': args.name,
        'duration_limit_seconds': args.duration,
        'status': 'incomplete',
        'audited_binaries': {x['name']: x['sha256'] for x in audit_result['artifacts']
                             if x['name'] in STAGE_C_BINARIES},
        'checks': {},
        'remote_directory': remote,
    }
    loaded = []
    (out / 'host-audit.json').write_text(json.dumps(audit_result, indent=2) + '\n')

    with tempfile.TemporaryDirectory(prefix='af6-stage-c-') as temp:
        device = Device(args.host, args.ssh_port, args.control_socket or temp + '/control')
        def collect_status():
            result = device.run('cat ' + remote + '/audio-status.json', check=False)
            if result.returncode == 0:
                value = json.loads(result.stdout)
                if value.get('run_id') != run_id:
                    raise RuntimeError('Audio status belongs to another run')
                with (out / 'audio-status.jsonl').open('a') as stream:
                    stream.write(json.dumps(value) + '\n')
                return value
            return None
        try:
            identity = device.run('cat /System/Library/CoreServices/SystemVersion.plist; sysctl -n hw.machine').stdout
            xml, machine = identity.rsplit('</plist>', 1)
            version = plistlib.loads((xml + '</plist>').encode())['ProductVersion']
            machine = machine.strip()
            if not str(version).startswith('6.') or machine not in ('iPhone5,1', 'iPhone5,2'):
                raise RuntimeError(f'Refusing non-target device: {machine}/{version}')
            manifest.update(machine=machine, product_version=version)

            device.run(f'mkdir -p {remote} && chown mobile:mobile {remote} && chmod 700 {remote}')
            manifest['binaries'] = {}
            for name in STAGE_C_BINARIES:
                local = base / 'bin' / name
                target = remote + '/' + name
                device.copy(local, target)
                device.run('chmod 755 ' + target)
                contents = subprocess.check_output(
                    ['ssh', '-p', str(device.port), *device.options, device.destination, 'cat ' + target],
                    timeout=30,
                )
                digest = hashlib.sha256(contents).hexdigest()
                if digest != hashlib.sha256(local.read_bytes()).hexdigest():
                    raise RuntimeError('Uploaded binary SHA-256 mismatch: ' + name)
                manifest['binaries'][name] = digest

            ver_res = device.run('su mobile -c ' + shlex.quote(remote + '/shairport-sync -V'), check=False)
            (out / 'shairport-sync-version.log').write_text(ver_res.stdout + ver_res.stderr)
            if ver_res.returncode != 0 or 'coreaudio' not in (ver_res.stdout + ver_res.stderr):
                raise RuntimeError('shairport-sync binary lacks coreaudio (iOS 6 RemoteIO) backend')
            manifest['checks']['shairport-sync-version'] = True

            label = 'com.tren.airfloat.stage-c.' + run_id
            nq_plist_path = remote + '/nqptp.plist'
            nq_plist = dict(
                Label=label + '.nqptp',
                RunAtLoad=True,
                KeepAlive=False,
                ProgramArguments=[remote + '/af6-run-bounded', str(args.duration + 15), remote + '/nqptp', '-vv'],
                StandardOutPath=remote + '/nqptp.stdout.log',
                StandardErrorPath=remote + '/nqptp.stderr.log',
            )
            (out / 'nqptp.plist').write_bytes(plistlib.dumps(nq_plist))
            device.copy(out / 'nqptp.plist', nq_plist_path)
            loaded.append(nq_plist_path)
            device.run('launchctl load ' + nq_plist_path)

            ready = False
            for _ in range(25):
                log = device.run('cat ' + remote + '/nqptp.stderr.log', check=False).stdout
                if 'running as mobile uid=501' in log:
                    ready = True
                    break
                time.sleep(0.1)
            if not ready:
                raise RuntimeError('NQPTP failed to bind UDP 319/320 or drop to mobile')
            manifest['checks']['nqptp-root-to-mobile'] = True
            time.sleep(0.2)

            conf = (
                'general = {\n'
                f'  name = {json.dumps(args.name, ensure_ascii=False)};\n'
                f'  port = {args.receiver_port};\n'
                '  service_type = "airplay2";\n'
                '  output_backend = "coreaudio";\n'
                '  mdns_backend = "dns-sd";\n'
                f'  nqptp_shared_memory_interface_name = "{smi_name}";\n'
                '};\n'
                'metadata = { enabled = "no"; };\n'
                'diagnostics = { log_verbosity = 1; statistics = "yes"; };\n'
            )
            (out / 'stage-c.conf').write_text(conf)
            device.copy(out / 'stage-c.conf', remote + '/stage-c.conf')

            rx_plist_path = remote + '/receiver.plist'
            rx_plist = dict(
                Label=label + '.receiver',
                UserName='mobile',
                GroupName='mobile',
                RunAtLoad=True,
                KeepAlive=False,
                EnvironmentVariables=dict(AF6_RUN_ID=run_id, AF6_STATUS_PATH=remote + '/audio-status.json'),
                ProgramArguments=[
                    remote + '/af6-run-bounded', str(args.duration),
                    remote + '/shairport-sync', '-c', remote + '/stage-c.conf',
                ],
                StandardOutPath=remote + '/receiver.stdout.log',
                StandardErrorPath=remote + '/receiver.stderr.log',
            )
            (out / 'receiver.plist').write_bytes(plistlib.dumps(rx_plist))
            device.copy(out / 'receiver.plist', rx_plist_path)
            loaded.append(rx_plist_path)
            device.run('launchctl load ' + rx_plist_path)

            last_err = None
            info = None
            digest = None
            for _ in range(15):
                try:
                    info, digest = read_info(args.receiver_host or args.host, args.receiver_port)
                    if info.get('name') != args.name or 'features' not in info:
                        raise ValueError('RTSP /info mismatch')
                    last_err = None
                    break
                except (OSError, ValueError) as err:
                    last_err = err
                    time.sleep(0.25)
            if last_err:
                raise RuntimeError('RTSP /info check failed: ' + str(last_err))
            manifest['checks']['shairport-ap2-coreaudio-info'] = True
            manifest['info'] = {
                'name': info.get('name'),
                'features': info.get('features'),
                'deviceID': info.get('deviceID'),
                'body_sha256': digest,
            }

            print('\n============================================================', flush=True)
            print(f'AirPlay 2 接收器已上线: "{args.name}" (端口 {args.receiver_port})', flush=True)
            print('请在 Mac 或另一台 iPhone 的隔空播放列表选择该设备并播放音乐（约 20~30 秒）：', flush=True)
            print('  1. 确认配对连接成功且 iPhone 5 正常出声；', flush=True)
            print('  2. 确认无明显杂音、卡顿或断流；', flush=True)
            print('  3. 锁屏 iPhone 5，确认后台持续播放。', flush=True)
            print(f'测试完成后按 Enter 立即结束并回收日志（最长自动等待 {args.duration} 秒）...', flush=True)
            print('============================================================\n', flush=True)

            deadline = time.monotonic() + args.duration
            next_status = 0
            last_display = None
            last_display_time = 0
            while time.monotonic() < deadline:
                if time.monotonic() >= next_status:
                    value = collect_status()
                    display = (value.get('rendered_timed_frames'), len(value.get('connections', [])),
                               value.get('interruptions')) if value else None
                    if value and (display != last_display or time.monotonic() - last_display_time >= 10):
                        print('RemoteIO: timed frames=%s, connections=%s, interruptions=%s' % (
                            value.get('rendered_timed_frames'), len(value.get('connections', [])),
                            value.get('interruptions')), flush=True)
                        last_display = display
                        last_display_time = time.monotonic()
                    next_status = time.monotonic() + 1
                remaining = max(0.1, min(1.0, deadline - time.monotonic()))
                if sys.stdin.isatty():
                    rlist, _, _ = select.select([sys.stdin], [], [], remaining)
                    if rlist:
                        sys.stdin.readline()
                        break
                else:
                    time.sleep(remaining)

            for path in reversed(loaded[:]):
                device.run('launchctl unload ' + path)
                loaded.remove(path)
            manifest['checks']['temporary-jobs-unloaded'] = True
            time.sleep(0.4)
            collect_status()

            cleanup = device.run(
                'su mobile -c ' + shlex.quote(remote + '/af6-nqptp-smoke --check-absent ' + smi_name),
                check=False,
            )
            (out / 'shared-memory-cleanup.log').write_text(cleanup.stdout + cleanup.stderr)
            manifest['checks']['shared-memory-cleanup'] = cleanup.returncode == 0
            manifest['status'] = 'collected'
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError, KeyboardInterrupt) as error:
            manifest['error'] = str(error)
        finally:
            for path in reversed(loaded):
                try:
                    device.run('launchctl unload ' + path)
                except (OSError, subprocess.SubprocessError):
                    manifest.setdefault('cleanup_required', []).append(path)
            for name in ('nqptp.stdout.log', 'nqptp.stderr.log', 'receiver.stdout.log', 'receiver.stderr.log'):
                try:
                    res = device.run('cat ' + remote + '/' + name, check=False)
                    (out / name).write_text(res.stdout + res.stderr)
                except (OSError, subprocess.SubprocessError):
                    pass
            if not args.control_socket:
                try:
                    device.close()
                except (OSError, subprocess.SubprocessError):
                    pass
            (out / 'report.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')

    (out / 'observations.json').write_text(json.dumps({
        'run_id': run_id,
        'ap2_paired_from_sender': None,
        'audible_music_on_device': None,
        'no_severe_distortion_or_dropouts': None,
        'locked_screen_playback_persisted': None,
        'note': 'Only the human tester may confirm these fields after observing this run.',
    }, indent=2, ensure_ascii=False) + '\n')

    gate = evaluate(out)
    (out / 'gate.json').write_text(json.dumps(gate, indent=2, ensure_ascii=False) + '\n')
    print(json.dumps(gate, indent=2, ensure_ascii=False))
    print('Evidence: ' + str(out))
    return {'passed': 0, 'failed': 1, 'pending': 2}[gate['status']]


if __name__ == '__main__':
    raise SystemExit(main())
