#!/usr/bin/env python3
"""Build and audit the standalone iOS 6 launchd package, without installing it."""
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import plistlib
import shlex
import shutil
import subprocess
import tarfile
from audit_stage_b import audit, FORBIDDEN
from build_stage_b import ROOT, environment, run, sha

PACKAGE = 'com.tren.airfloat.ap2-service'
VERSION = '0.1.0-2'
LABEL = 'com.tren.airfloat.ap2'
PLIST = '/Library/LaunchDaemons/' + LABEL + '.plist'


def tar_bytes(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode='w', format=tarfile.GNU_FORMAT) as tar:
        # Old dpkg does not create missing parents while unpacking regular files.
        # Do not ship ownership/mode changes for shared ancestors such as /var/mobile.
        owned = {'usr/local/libexec/airfloat6': (0o755,0,0),
                 'usr/share/doc/airfloat6-ap2': (0o755,0,0),
                 'var/mobile/Library/AirFloat': (0o700,501,501)}
        directories = {}
        for name in files:
            for root, attrs in owned.items():
                if name.startswith(root + '/'):
                    parent = Path(name).parent
                    while str(parent).startswith(root):
                        directories[str(parent)] = attrs
                        if str(parent) == root: break
                        parent = parent.parent
        for name, (mode, uid, gid) in sorted(directories.items(), key=lambda x:(len(Path(x[0]).parts),x[0])):
            info = tarfile.TarInfo('./'+name+'/');info.type=tarfile.DIRTYPE
            info.mode=mode;info.uid=uid;info.gid=gid;info.mtime=0;tar.addfile(info)
        for name, (data, mode, uid, gid) in sorted(files.items()):
            info = tarfile.TarInfo('./' + name); info.size = len(data); info.mode = mode
            info.uid = uid; info.gid = gid; info.mtime = 0
            tar.addfile(info, io.BytesIO(data))
    return gzip.compress(buffer.getvalue(), mtime=0)


def build(base, out):
    result = audit(base)
    if result['errors']: raise ValueError('Core artifact audit failed: ' + repr(result['errors']))
    out.mkdir(parents=True, exist_ok=True)
    env, _ = environment(base)
    binary = out / 'airfloatd'
    with (out / 'build.log').open('w') as log:
        run([env['CC'], *shlex.split(env['CFLAGS']), *shlex.split(env['CPPFLAGS']),
             ROOT / 'Services/AP2/airfloatd.c', *shlex.split(env['LDFLAGS']), '-lgcc_s.1',
             '-o', binary], ROOT, env, log)
        run(['ldid', '-S', binary], ROOT, env, log)
    arch = subprocess.check_output(['lipo','-archs',str(binary)],text=True).strip()
    loads = subprocess.check_output(['otool','-l',str(binary)],text=True)
    symbols = subprocess.check_output(['nm','-u',str(binary)],text=True)
    deps = subprocess.check_output(['otool','-L',str(binary)],text=True)
    if arch != 'armv7' or 'version 6.0' not in loads or FORBIDDEN.search(symbols):
        raise ValueError('Supervisor architecture / deployment / symbol audit failed')
    if any(x.strip().split(' (')[0] not in ['/usr/lib/libSystem.B.dylib','/usr/lib/libgcc_s.1.dylib']
           for x in deps.splitlines()[1:]): raise ValueError('Unexpected supervisor dynamic dependency')
    (out/'supervisor-loads.txt').write_text(loads);(out/'supervisor-dependencies.txt').write_text(deps)
    config = '''// Standalone AP2 prototype. No automatic classic fallback.
general = {
  name = "AirFloat6 AP2";
  port = 7000;
  service_type = "airplay2";
  output_backend = "coreaudio";
  mdns_backend = "dns-sd";
  nqptp_shared_memory_interface_name = "/airfloat6ap2";
};
metadata = { enabled = "no"; };
diagnostics = { log_verbosity = 1; };
'''
    plist = dict(Label=LABEL, RunAtLoad=True, KeepAlive=True, ThrottleInterval=5, Umask=63,
                 ProgramArguments=['/usr/local/libexec/airfloat6/airfloatd'],
                 StandardOutPath='/var/log/airfloat6/service.log',
                 StandardErrorPath='/var/log/airfloat6/service.log',
                 AbandonProcessGroup=False, ExitTimeOut=10)
    data = {}
    for name, source in [('airfloatd',binary),('nqptp',base/'bin/nqptp'),('shairport-sync',base/'bin/shairport-sync')]:
        data['usr/local/libexec/airfloat6/'+name] = (source.read_bytes(),0o755,0,0)
    data[PLIST.lstrip('/')] = (plistlib.dumps(plist),0o644,0,0)
    data['var/mobile/Library/AirFloat/ap2.conf'] = (config.encode(),0o600,501,501)
    for path in (base/'licenses').rglob('*'):
        if path.is_file():
            data['usr/share/doc/airfloat6-ap2/licenses/'+str(path.relative_to(base/'licenses'))] = (path.read_bytes(),0o644,0,0)
    data['usr/share/doc/airfloat6-ap2/sources.lock.json'] = ((ROOT/'ports/ios6/sources.lock.json').read_bytes(),0o644,0,0)
    readme = ('AirFloat6 AP2 standalone prototype. Source and relinking/build instructions are in\n'
              'the accompanying airfloat6-ap2-source-0.1.0-1.tar.gz bundle.\n'
              'Config: /var/mobile/Library/AirFloat/ap2.conf\n'
              'Status: /var/run/airfloat6/status.json and /var/mobile/Library/AirFloat/service-audio.json\n'
              'Logs: /var/log/airfloat6/service.log (bounded to about 1 MiB).\n'
              'AP2 from Mac has played; iPhone sender compatibility and multi-room remain unverified.\n')
    data['usr/share/doc/airfloat6-ap2/README'] = (readme.encode(),0o644,0,0)
    pre = f'''#!/bin/sh
set -eu
if launchctl list '{LABEL}' >/dev/null 2>&1; then
    launchctl unload '{PLIST}' || exit 1
fi
'''
    post = f'''#!/bin/sh
set -eu
mkdir -p /var/mobile/Library/AirFloat /var/log/airfloat6 /var/run/airfloat6
chown mobile:mobile /var/mobile/Library/AirFloat /var/mobile/Library/AirFloat/ap2.conf
chmod 700 /var/mobile/Library/AirFloat
chmod 600 /var/mobile/Library/AirFloat/ap2.conf
chown 0:0 /var/log/airfloat6 /var/run/airfloat6 '{PLIST}'
chmod 700 /var/log/airfloat6
chmod 755 /var/run/airfloat6
chmod 644 '{PLIST}'
launchctl load '{PLIST}'
'''
    remove = '''#!/bin/sh
set -eu
rm -f /var/run/airfloat6/status.json /var/run/airfloat6/status.json.tmp /var/run/airfloat6/lock
'''
    control = (f'Package: {PACKAGE}\nName: AirFloat6 AP2 Service\nVersion: {VERSION}\n'
       'Architecture: iphoneos-arm\nMaintainer: AirFloat Contributors\nSection: Multimedia\n'
       'Depends: firmware (>= 6.0), firmware (<< 7.0)\n'
       'Conflicts: com.tren.airfloat\n'
       'Description: Standalone launchd AirPlay 2 audio receiver prototype for iOS 6.\n')
    controls = {n:(text.encode(),mode,0,0) for n,text,mode in
       [('control',control,0o644),('conffiles','/var/mobile/Library/AirFloat/ap2.conf\n',0o644),
        ('preinst',pre,0o755),('prerm',pre,0o755),('postinst',post,0o755),('postrm',remove,0o755)]}
    dest = out / f'{PACKAGE}_{VERSION}_iphoneos-arm.deb'
    with dest.open('wb') as f:
        f.write(b'!<arch>\n')
        for name, payload in [('debian-binary',b'2.0\n'),('control.tar.gz',tar_bytes(controls)),('data.tar.gz',tar_bytes(data))]:
            header = f'{name:<16}{0:<12}{0:<6}{0:<6}{"100644":<8}{len(payload):<10}`\n'
            assert len(header)==60; f.write(header.encode());f.write(payload)
            if len(payload)%2:f.write(b'\n')
    members = subprocess.check_output(['ar','t',str(dest)],text=True).splitlines()
    if members != ['debian-binary','control.tar.gz','data.tar.gz']:raise ValueError('Unexpected package archive members')
    for member, expected in [('control.tar.gz',controls),('data.tar.gz',data)]:
        raw = subprocess.check_output(['ar','p',str(dest),member])
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as tar:
            actual={m.name.removeprefix('./'):tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
        assert actual=={n:v[0] for n,v in expected.items()}
    source_bundle = out / ('airfloat6-ap2-source-'+VERSION+'.tar.gz')
    with tarfile.open(source_bundle,'w:gz') as tar:
        for folder in ['Services/AP2','ports/ios6','scripts/ap2','Diagnostics/AP2Port','Tests/AP2Port','docs/ap2']:
            for path in (ROOT/folder).rglob('*'):
                if path.is_file() and '__pycache__' not in path.parts:tar.add(path,arcname='airfloat6-ap2/'+str(path.relative_to(ROOT)))
        for path in (base/'downloads').iterdir():tar.add(path,arcname='airfloat6-ap2/build/stage-b/downloads/'+path.name)
    summary = dict(package=str(dest),sha256=sha(dest),source_bundle=str(source_bundle),source_sha256=sha(source_bundle),
       members=members, binaries={n:hashlib.sha256(v[0]).hexdigest() for n,v in data.items() if n.startswith('usr/local/libexec')})
    (out/'package-audit.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary,indent=2));return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--build-dir',type=Path,default=ROOT/'build/stage-c-build')
    p.add_argument('--output',type=Path,default=ROOT/'build/ap2-service');a=p.parse_args();build(a.build_dir.resolve(),a.output.resolve())
