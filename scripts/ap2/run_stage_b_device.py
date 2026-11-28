#!/usr/bin/env python3
"""Bounded Stage B checks on an explicitly named iOS 6 iPhone 5; no audio or boot service."""
import argparse
import datetime
import hashlib
import json
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import socket
import subprocess
import tempfile
import time
from audit_stage_b import audit, PROGRAMS
from run_device import Device
from build_stage_b import ROOT


def read_info(host, port):
    with socket.create_connection((host, port), timeout=2) as stream:
        stream.sendall(b'GET /info RTSP/1.0\r\nCSeq: 1\r\nContent-Length: 0\r\n\r\n')
        response = b''; size = None; offset = None
        while len(response) < 65536:
            chunk = stream.recv(min(4096, 65536 - len(response)))
            if not chunk: break
            response += chunk
            if offset is None and b'\r\n\r\n' in response:
                header, _ = response.split(b'\r\n\r\n', 1)
                if not header.startswith(b'RTSP/1.0 200 '): raise ValueError('RTSP /info did not return 200')
                match = re.search(rb'^Content-Length:\s*(\d+)\s*$', header, re.I | re.M)
                if not match: raise ValueError('Missing RTSP content length')
                offset = len(header) + 4; size = int(match[1])
                if not 1 <= size <= 65536 - offset: raise ValueError('Invalid RTSP content length')
            if offset is not None and len(response) >= offset + size:
                body = response[offset:offset + size]
                return plistlib.loads(body), hashlib.sha256(body).hexdigest()
        raise ValueError('Incomplete RTSP /info response')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', required=True)
    parser.add_argument('--ssh-port', type=int, default=22)
    parser.add_argument('--control-socket', help='Optional existing authenticated SSH ControlPath')
    parser.add_argument('--receiver-host', help='Direct device host for the diagnostic RTSP connection (defaults to --host)')
    parser.add_argument('--receiver-port', type=int, default=17001)
    parser.add_argument('--build-dir', type=Path, default=ROOT / 'build/stage-b')
    args = parser.parse_args()
    if (not re.fullmatch(r'[A-Za-z0-9_.:-]+', args.host) or not 1 <= args.ssh_port <= 65535
            or not 1024 <= args.receiver_port <= 65535):
        parser.error('Invalid SSH endpoint')
    base = args.build_dir.resolve()
    if audit(base)['errors']:
        parser.error('Host artifact audit failed; see audit/report.json')
    run_id = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3)
    out = base / 'device' / run_id; out.mkdir(parents=True, mode=0o700)
    remote = '/var/mobile/Library/AirFloat/StageB-' + run_id
    manifest = {'schema': 1, 'milestone': 'B', 'run_id': run_id, 'host': args.host,
                'status': 'incomplete', 'checks': {}, 'airplay2_verified': False,
                'multiroom_verified': False, 'remote_directory': remote}
    loaded = []
    with tempfile.TemporaryDirectory(prefix='af6-stage-b-') as temp:
        device = Device(args.host, args.ssh_port, args.control_socket or temp + '/control')
        plist_path = remote + '/nqptp.plist'
        def run(command, name):
            result = device.run(command, check=False, timeout=45)
            (out / (name + '.log')).write_text(result.stdout + result.stderr)
            manifest['checks'][name] = result.returncode == 0
            if result.returncode:
                raise RuntimeError(name + ' failed: ' + (result.stderr or result.stdout)[-1500:])
            return result.stdout
        try:
            identity = device.run('cat /System/Library/CoreServices/SystemVersion.plist; sysctl -n hw.machine').stdout
            xml, machine = identity.rsplit('</plist>', 1)
            version = plistlib.loads((xml + '</plist>').encode())['ProductVersion']
            machine = machine.strip()
            if not str(version).startswith('6.') or machine not in ['iPhone5,1', 'iPhone5,2']:
                raise RuntimeError('Refusing non-target device: ' + machine + '/' + version)
            manifest.update(machine=machine, product_version=version)
            device.run('mkdir -p ' + remote + ' && chown mobile:mobile ' + remote + ' && chmod 700 ' + remote)
            manifest['binaries'] = {}
            for name in PROGRAMS:
                local = base / 'bin' / name; target = remote + '/' + name
                device.copy(local, target)
                device.run('chmod 755 ' + target)
                contents = subprocess.check_output(['ssh', '-p', str(device.port), *device.options,
                                                    device.destination, 'cat ' + target], timeout=30)
                digest = hashlib.sha256(contents).hexdigest()
                if digest != hashlib.sha256(local.read_bytes()).hexdigest():
                    raise RuntimeError('Uploaded artifact hash mismatch: ' + name)
                manifest['binaries'][name] = digest
            for name in ['nqptp', 'shairport-sync']:
                run('su mobile -c ' + shlex.quote(remote + '/' + name + ' -V'), name + '-version')
            run('su mobile -c ' + shlex.quote(remote + '/af6-run-bounded 30 ' +
                                             remote + '/af6-dependency-smoke'), 'dependencies-mobile')
            label = 'com.tren.airfloat.stage-b.' + run_id
            plist = dict(Label=label, RunAtLoad=True, KeepAlive=False,
                         ProgramArguments=[remote + '/af6-run-bounded', '25', remote + '/nqptp', '-v'],
                         StandardOutPath=remote + '/nqptp.stdout.log',
                         StandardErrorPath=remote + '/nqptp.stderr.log')
            local_plist = out / 'nqptp.plist'; local_plist.write_bytes(plistlib.dumps(plist))
            device.copy(local_plist, plist_path)
            loaded.append(plist_path)
            device.run('launchctl load ' + plist_path)
            # Readiness means control sockets are about to be opened, after dropping UID.
            ready = False
            for _ in range(20):
                log = device.run('cat ' + remote + '/nqptp.stderr.log', check=False).stdout
                if 'running as mobile uid=501' in log:
                    ready = True; break
                time.sleep(0.1)
            if not ready:
                raise RuntimeError('NQPTP failed to bind/drop privileges; inspect its log')
            manifest['checks']['nqptp-root-to-mobile'] = True
            time.sleep(0.2)
            names = []
            for i in range(2):
                text = run('su mobile -c ' + shlex.quote(remote + '/af6-nqptp-smoke'), 'nqptp-smi11-mobile-' + str(i))
                match = re.search(r'name=(/af6b-\d+)\b', text)
                if not match: raise RuntimeError('Missing diagnostic shared-memory identity')
                names.append(match[1])
            # Full receiver initialization, with explicit AP2 service and a dummy sink.
            # The temporary name/port and dedicated SMI avoid the installed classic receiver.
            receiver_name = 'AirFloat6 Stage B ' + run_id[-6:]
            config = ('general = { name = "' + receiver_name + '"; port = ' + str(args.receiver_port) + '; '
                      'service_type = "airplay2"; output_backend = "dummy"; mdns_backend = "dns-sd"; '
                      'nqptp_shared_memory_interface_name = "/af6b-' + run_id[-6:] + '"; };\n'
                      'metadata = { enabled = "no"; };\ndiagnostics = { log_verbosity = 1; };\n')
            local_config = out / 'diagnostic.conf'; local_config.write_text(config)
            device.copy(local_config, remote + '/diagnostic.conf')
            receiver_plist = dict(Label=label + '.receiver', UserName='mobile', GroupName='mobile',
                RunAtLoad=True, KeepAlive=False,
                ProgramArguments=[remote + '/af6-run-bounded', '15', remote + '/shairport-sync',
                                  '-c', remote + '/diagnostic.conf'],
                StandardOutPath=remote + '/receiver.stdout.log', StandardErrorPath=remote + '/receiver.stderr.log')
            local_plist = out / 'receiver.plist'; local_plist.write_bytes(plistlib.dumps(receiver_plist))
            receiver_path = remote + '/receiver.plist'
            device.copy(local_plist, receiver_path)
            loaded.append(receiver_path)
            device.run('launchctl load ' + receiver_path)
            last_error = None
            for _ in range(12):
                try:
                    info, digest = read_info(args.receiver_host or args.host, args.receiver_port)
                    if info.get('name') != receiver_name or 'features' not in info or 'deviceID' not in info:
                        raise ValueError('RTSP /info identity does not match the diagnostic receiver')
                    last_error = None; break
                except (OSError, ValueError) as error:
                    last_error = error; time.sleep(0.2)
            if last_error: raise RuntimeError(str(last_error))
            manifest['checks']['shairport-ap2-dummy-startup-and-info'] = True
            manifest['info'] = {k: info[k] for k in ['name', 'features', 'deviceID']}
            manifest['info']['body_sha256'] = digest
            for path in reversed(loaded[:]):
                device.run('launchctl unload ' + path)
                loaded.remove(path)
            time.sleep(0.3)
            names.append('/af6b-' + run_id[-6:])
            for i, name in enumerate(names):
                run('su mobile -c ' + shlex.quote(remote + '/af6-nqptp-smoke --check-absent ' + name),
                    'shared-memory-cleanup-' + str(i))
            manifest['status'] = 'passed'
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
            manifest['error'] = str(error)
        finally:
            for path in reversed(loaded):
                try:
                    device.run('launchctl unload ' + path)
                except (OSError, subprocess.SubprocessError):
                    manifest.setdefault('cleanup_required', []).append(path)
                    manifest['status'] = 'incomplete'
            for name in ['nqptp.stdout.log', 'nqptp.stderr.log', 'receiver.stdout.log', 'receiver.stderr.log']:
                try:
                    result = device.run('cat ' + remote + '/' + name, check=False)
                    (out / name).write_text(result.stdout + result.stderr)
                except (OSError, subprocess.SubprocessError):
                    pass
            if not args.control_socket:
                device.close()
            (out / 'report.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))
    print('Evidence: ' + str(out))
    return 0 if manifest['status'] == 'passed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
