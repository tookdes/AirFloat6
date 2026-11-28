#!/usr/bin/env python3
"""Run Stage A on an explicitly selected iOS 6 iPhone 5. No AP2 receiver is installed."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).parent))
from evaluate_gate import evaluate
from validate_package import validate

PROBE = '/usr/local/libexec/airfloat-ap2-probe'
REPORTS = ('system-mobile', 'ports-root', 'ports-drop-mobile', 'clock-shm-mobile', 'audio-44100', 'audio-48000')


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n')


class Device:
    def __init__(self, host, port, control):
        self.destination = 'root@' + host
        self.options = ['-o', 'ControlMaster=auto', '-o', 'ControlPersist=600', '-o', 'ControlPath=' + control,
                        '-o', 'ConnectTimeout=8', '-o', 'StrictHostKeyChecking=yes',
                        '-o', 'HostKeyAlgorithms=+ssh-rsa', '-o', 'PubkeyAcceptedAlgorithms=+ssh-rsa']
        self.port = port

    def run(self, command, check=True, timeout=40):
        return subprocess.run(['ssh', '-p', str(self.port), *self.options, self.destination, command],
                              capture_output=True, text=True, check=check, timeout=timeout)

    def copy(self, local, remote):
        subprocess.run(['scp', '-O', '-P', str(self.port), *self.options, str(local),
                        self.destination + ':' + shlex.quote(remote)], check=True, timeout=60)

    def close(self):
        subprocess.run(['ssh', '-p', str(self.port), *self.options, '-O', 'exit', self.destination],
                       capture_output=True, timeout=10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True, help='Explicit device IP/SSH alias, or localhost with --ssh-port for USB forwarding')
    parser.add_argument('--ssh-port', type=int, default=22)
    parser.add_argument('--package', type=Path, default=ROOT / 'Diagnostics/AP2Probe/packages/com.tren.airfloat.ap2-probe_0.1.0_iphoneos-arm.deb')
    parser.add_argument('--audio-seconds', type=int, default=180)
    args = parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.:-]+', args.host) or not 1 <= args.ssh_port <= 65535:
        parser.error('Invalid SSH host/port')
    if not 180 <= args.audio_seconds <= 7200:
        parser.error('--audio-seconds must be between 180 and 7200')
    if not args.package.is_file():
        parser.error('Build the diagnostic package first with scripts/ap2/build_probe.sh')
    try:
        audited_package = validate(args.package)
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        parser.error('Diagnostic package audit failed: ' + str(error))
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
    output = ROOT / 'build/ap2-probe-device' / run_id
    output.mkdir(parents=True, mode=0o700)
    remote = '/var/mobile/Library/AirFloat/AP2Probe-' + run_id
    manifest = dict(schema=1, run_id=run_id, host=args.host, ssh_port=args.ssh_port,
                    package_sha256=hashlib.sha256(args.package.read_bytes()).hexdigest(),
                    status='not-connected', audio_seconds=args.audio_seconds)
    write_json(output / 'run.json', manifest)
    loaded = []
    with tempfile.TemporaryDirectory(prefix='af6ssh-') as temp:
        device = Device(args.host, args.ssh_port, temp + '/control')
        connected = False
        try:
            # Check identity BEFORE installing or writing anything on the device.
            identity = device.run('cat /System/Library/CoreServices/SystemVersion.plist; sysctl -n hw.machine')
            connected = True
            xml, machine = identity.stdout.rsplit('</plist>', 1)
            version = plistlib.loads((xml + '</plist>').encode())['ProductVersion']
            machine = machine.strip()
            if not str(version).startswith('6.') or machine not in ('iPhone5,1', 'iPhone5,2'):
                raise RuntimeError('Refusing non-target device: ' + machine + ' / ' + str(version))
            manifest.update(status='connected', product_version=version, machine=machine)
            device.run('mkdir -p ' + shlex.quote(remote) + ' && chown mobile:mobile ' + shlex.quote(remote) +
                       ' && chmod 700 ' + shlex.quote(remote))
            device.copy(args.package, remote + '/probe.deb')
            installed = device.run('dpkg -i ' + shlex.quote(remote + '/probe.deb'))
            (output / 'install.log').write_text(installed.stdout + installed.stderr)
            manifest['binary_sha256'] = device.run('shasum -a 256 ' + PROBE, check=False).stdout.split(' ')[0].strip()
            if not re.fullmatch(r'[0-9a-f]{64}', manifest['binary_sha256']):
                # Old iOS need not have shasum. Hash the installed executable locally.
                binary = subprocess.run(['ssh', '-p', str(device.port), *device.options, device.destination,
                                         'cat ' + PROBE], capture_output=True, check=True, timeout=30).stdout
                manifest['binary_sha256'] = hashlib.sha256(binary).hexdigest()
            if manifest['binary_sha256'] != audited_package['binary_sha256']:
                raise RuntimeError('Installed binary does not match the audited diagnostic package')
            write_json(output / 'run.json', manifest)
            ownership = device.run('(netstat -an 2>/dev/null || true); '
                '(command -v lsof >/dev/null 2>&1 && lsof -nP -iUDP:319 -iUDP:320 2>/dev/null || true)', check=False)
            (output / 'ports-before.log').write_text(ownership.stdout + ownership.stderr)
            commands = [
                ('system-mobile', 'system', True),
                ('ports-root', 'ports', False),
                ('ports-drop-mobile', 'ports-drop-mobile', False),
                ('clock-shm-mobile', 'clock-shm', True),
            ]
            for name, command, mobile in commands:
                command = PROBE + ' ' + command + ' --result ' + shlex.quote(remote + '/' + name + '.json')
                if mobile:
                    command = 'su mobile -c ' + shlex.quote(command)
                result = device.run(command, check=False)
                (output / (name + '.log')).write_text(result.stdout + result.stderr)
                if result.returncode:
                    raise RuntimeError(name + ' failed; stopping before audio/UI work')
            print('将依次播放 44.1/48 kHz 低幅度测试音。请在两轮中确认声音、锁屏及关闭 AirFloat 界面后的持续播放。', flush=True)
            for rate in (44100, 48000):
                label = 'com.tren.airfloat.ap2-probe.' + run_id + '.' + str(rate)
                name = 'audio-' + str(rate)
                plist_path = remote + '/' + name + '.plist'
                plist = dict(Label=label, UserName='mobile', GroupName='mobile', RunAtLoad=True,
                    KeepAlive=False, ProgramArguments=[PROBE, 'audio', '--seconds', str(args.audio_seconds),
                    '--rate', str(rate), '--result', remote + '/' + name + '.json'],
                    StandardOutPath=remote + '/' + name + '.stdout.log',
                    StandardErrorPath=remote + '/' + name + '.stderr.log')
                local_plist = output / (name + '.plist')
                local_plist.write_bytes(plistlib.dumps(plist, fmt=plistlib.FMT_XML))
                device.copy(local_plist, plist_path)
                # Always register cleanup, including an uncertain SSH response to load.
                loaded.append(plist_path)
                device.run('launchctl load ' + shlex.quote(plist_path))
                deadline = time.monotonic() + args.audio_seconds + 40
                completed = False
                while time.monotonic() < deadline:
                    time.sleep(5)
                    progress = device.run('cat ' + shlex.quote(remote + '/' + name + '.json'), check=False)
                    if progress.returncode:
                        continue
                    value = json.loads(progress.stdout)
                    if value.get('completion') in ('completed', 'failed', 'cancelled'):
                        completed = True
                        if value.get('passed') is not True:
                            raise RuntimeError(name + ' failed; inspect collected audio report')
                        break
                if not completed:
                    raise RuntimeError(name + ' timed out; no background-audio pass is assumed')
                device.run('launchctl unload ' + shlex.quote(plist_path))
                loaded.remove(plist_path)
            manifest['status'] = 'machine-tests-completed-human-observation-required'
        except (subprocess.SubprocessError, OSError, ValueError, RuntimeError, KeyError) as error:
            manifest.update(status='incomplete', error=str(error))
            if isinstance(error, subprocess.CalledProcessError):
                (output / 'transport-error.log').write_text((error.stdout or '') + (error.stderr or ''))
            print('Stage A 未通过：' + str(error), file=sys.stderr)
        finally:
            if connected:
                for path in loaded:
                    try:
                        device.run('launchctl unload ' + shlex.quote(path), check=False)
                    except (subprocess.SubprocessError, OSError):
                        manifest['cleanup_required'] = list(loaded)
                for name in REPORTS:
                    try:
                        result = device.run('cat ' + shlex.quote(remote + '/' + name + '.json'), check=False)
                        if result.returncode == 0:
                            (output / (name + '.json')).write_text(result.stdout)
                    except (subprocess.SubprocessError, OSError):
                        pass
                for rate in (44100, 48000):
                    for stream in ('stdout', 'stderr'):
                        try:
                            result = device.run('cat ' + shlex.quote(remote + '/audio-' + str(rate) + '.' + stream + '.log'), check=False)
                            if not result.returncode:
                                (output / ('audio-' + str(rate) + '.' + stream + '.log')).write_text(result.stdout)
                        except (subprocess.SubprocessError, OSError):
                            pass
            write_json(output / 'run.json', manifest)
            try:
                device.close()
            except (subprocess.SubprocessError, OSError):
                pass
    write_json(output / 'observations.json', dict(run_id=run_id, audible_44100=None, audible_48000=None,
               locked_during_audio=None, airfloat_ui_closed_during_audio=None,
               note='Only the human tester may confirm these fields after observing this run.'))
    result = evaluate(output)
    write_json(output / 'gate.json', result)
    print('Evidence: ' + str(output))
    print('Stage A: ' + result['status'])
    return {'passed': 0, 'failed': 1, 'pending': 2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
