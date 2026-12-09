#!/usr/bin/env python3
"""Install the standalone receiver, verify supervision, and roll back on failure."""
import argparse
import datetime
import hashlib
import io
import json
from pathlib import Path
import plistlib
import re
import secrets
import shlex
import subprocess
import tempfile
import tarfile
import time
from build_stage_b import ROOT
from build_service import LABEL, PLIST, PACKAGE
from run_device import Device
from run_stage_b_device import read_info


def package_identity(path):
    raw = subprocess.check_output(['ar', 'p', str(path), 'control.tar.gz'])
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        member = next(m for m in archive.getmembers() if m.name.removeprefix('./') == 'control')
        fields = dict(line.split(': ', 1) for line in archive.extractfile(member).read().decode().splitlines()
                      if ': ' in line and not line.startswith(' '))
    return fields


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--host',required=True);p.add_argument('--ssh-port',type=int,default=22)
    p.add_argument('--receiver-name',default='iPhone 5');
    p.add_argument('--control-socket');p.add_argument('--remove-classic-app',action='store_true')
    p.add_argument('--rollback-service-package',type=Path,
                   help='Required when upgrading: exact currently installed service .deb')
    p.add_argument('--output',type=Path,default=ROOT/'build/ap2-service')
    a=p.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_.:-]+',a.host) or not 1<=a.ssh_port<=65535:p.error('Invalid endpoint')
    base=a.output.resolve();audit=json.loads((base/'package-audit.json').read_text());package=Path(audit['package'])
    if hashlib.sha256(package.read_bytes()).hexdigest()!=audit['sha256']:p.error('Package audit/hash mismatch')
    run_id=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+secrets.token_hex(3)
    out=base/'deploy'/run_id;out.mkdir(parents=True,mode=0o700)
    remote='/var/mobile/Library/AirFloat/ServiceDeploy-'+run_id
    result=dict(schema=1,run_id=run_id,status='incomplete',checks={},remote_backup=remote,
                airplay2_iphone_sender_verified=False,multiroom_verified=False)
    removed=False;installed=False;previous_service=False
    rollback_deb=base/'backup/com.tren.airfloat_1.3.2-5_iphoneos-arm.deb'
    with tempfile.TemporaryDirectory(prefix='af6-install-') as tmp:
        d=Device(a.host,a.ssh_port,a.control_socket or tmp+'/control')
        def command(text,name,check=True):
            r=d.run(text,check=False,timeout=90)
            (out/(name+'.log')).write_text(r.stdout+r.stderr)
            if check and r.returncode:raise RuntimeError(name+' failed: '+(r.stderr or r.stdout)[-1200:])
            return r
        def state():return json.loads(d.run('cat /var/run/airfloat6/status.json').stdout)
        def ready(previous=None,changed=()):
            deadline=time.monotonic()+35;last=None
            while time.monotonic()<deadline:
                try:
                    s=state()
                    if not all(s.get(k,0)>0 for k in ['supervisor_pid','nqptp_pid','receiver_pid']):raise ValueError('child not ready')
                    if previous and any(s[k]==previous[k] for k in changed):raise ValueError('awaiting child restart')
                    info,_=read_info(a.host,7000)
                    if info.get('name')!=a.receiver_name:raise ValueError('wrong receiver identity')
                    return s,info
                except (OSError,ValueError,subprocess.SubprocessError) as e:last=e;time.sleep(.4)
            raise RuntimeError('Service readiness failed: '+str(last))
        try:
            identity=d.run('cat /System/Library/CoreServices/SystemVersion.plist; sysctl -n hw.machine').stdout
            xml,machine=identity.rsplit('</plist>',1);version=plistlib.loads((xml+'</plist>').encode())['ProductVersion']
            if machine.strip() not in ['iPhone5,1','iPhone5,2'] or not version.startswith('6.'):raise RuntimeError('Wrong target device')
            result.update(machine=machine.strip(),product_version=version,package_sha256=audit['sha256'])
            query=d.run("dpkg-query -W -f='${Status}\n${Version}\n' "+PACKAGE,check=False)
            previous_service=query.returncode==0 and query.stdout.startswith('install ok installed\n')
            if previous_service:
                previous_version=query.stdout.splitlines()[1]
                if not a.rollback_service_package:raise RuntimeError('Upgrade requires --rollback-service-package')
                fields=package_identity(a.rollback_service_package)
                if (fields.get('Package'),fields.get('Version'),fields.get('Architecture')) != (PACKAGE,previous_version,'iphoneos-arm'):
                    raise RuntimeError('Rollback package does not match the installed service')
                result['previous_service_version']=previous_version
                try:
                    prior_info,_=read_info(a.host,7000)
                    result['previous_device_id']=prior_info.get('deviceID')
                except (OSError,ValueError):
                    pass # A wedged receiver may not answer; preserve the on-device config regardless.
            has_app=d.run('test -d /Applications/AirFloat.app',check=False).returncode==0
            if has_app and not a.remove_classic_app:raise RuntimeError('Classic App is installed; explicit --remove-classic-app required')
            command('mkdir -p '+remote+' && chmod 700 '+remote,'backup-directory')
            if previous_service:
                d.copy(a.rollback_service_package,remote+'/previous-service.deb')
                saved=subprocess.check_output(['ssh','-p',str(d.port),*d.options,d.destination,'cat '+remote+'/previous-service.deb'])
                digest=hashlib.sha256(saved).hexdigest()
                if digest!=hashlib.sha256(a.rollback_service_package.read_bytes()).hexdigest():raise RuntimeError('Rollback upload hash mismatch')
                result['rollback_service_sha256']=digest
            if has_app:
                if not rollback_deb.exists():raise RuntimeError('Missing local rollback package')
                command('tar -czf '+remote+'/AirFloat.app.tar.gz /Applications/AirFloat.app && '
                        'cp -p /var/mobile/Library/Preferences/com.tren.airfloat.plist '+remote+'/preferences.plist', 'backup-classic')
                d.copy(rollback_deb,remote+'/previous-app.deb')
            command('if [ -f /var/mobile/Library/AirFloat/ap2.conf ]; then cp -p '
                    '/var/mobile/Library/AirFloat/ap2.conf '+remote+'/previous-ap2.conf; fi','backup-config')
            d.copy(package,remote+'/service.deb')
            uploaded=subprocess.check_output(['ssh','-p',str(d.port),*d.options,d.destination,'cat '+remote+'/service.deb'])
            if hashlib.sha256(uploaded).hexdigest()!=audit['sha256']:raise RuntimeError('Upload hash mismatch')
            if has_app:
                jobs=d.run('launchctl list').stdout
                for line in jobs.splitlines():
                    cols=line.split()
                    if len(cols)==3 and cols[0].isdigit() and cols[2].startswith('UIKitApplication:com.tren.airfloat['):
                        command('launchctl stop '+shlex.quote(cols[2]),'stop-classic')
                command('dpkg -r com.tren.airfloat','remove-classic');removed=True
                command('if [ -d /Applications/AirFloat.app ]; then mv /Applications/AirFloat.app '+
                        remote+'/unmanaged-app-remainders; fi','preserve-app-remainders')
                command("if command -v uicache >/dev/null 2>&1; then su mobile -c uicache; fi",'refresh-app-cache',check=False)
            installed=True
            command('dpkg --force-confold -i '+remote+'/service.deb','install-service')
            for path,digest in audit['binaries'].items():
                data=subprocess.check_output(['ssh','-p',str(d.port),*d.options,d.destination,'cat /'+path])
                if hashlib.sha256(data).hexdigest()!=digest:raise RuntimeError('Installed binary mismatch: '+path)
            result['checks']['installed-binary-hashes']=True
            initial,info=ready();result['info']={k:info.get(k) for k in ['name','deviceID','features']}
            if result.get('previous_device_id'):
                if info.get('deviceID')!=result['previous_device_id']:raise RuntimeError('Receiver device identity changed')
                result['checks']['device-identity-preserved']=True
            result['checks']['standalone-startup']=True
            command('kill -TERM '+str(initial['receiver_pid']),'restart-receiver')
            restarted,_=ready(initial,('receiver_pid',));result['checks']['receiver-auto-restart']=True
            command('kill -TERM '+str(restarted['nqptp_pid']),'restart-timing')
            coordinated,_=ready(restarted,('nqptp_pid','receiver_pid'))
            result['checks']['nqptp-and-receiver-coordinated-restart']=True
            command('launchctl unload '+PLIST+' && launchctl load '+PLIST,'reload-launchd')
            final,_=ready(coordinated,('supervisor_pid','nqptp_pid','receiver_pid'))
            result['checks']['launchd-reload']=True
            audio=json.loads(d.run('cat /var/mobile/Library/AirFloat/service-audio.json').stdout)
            if audio.get('uid')!=501 or audio.get('backend')!='remoteio':raise RuntimeError('Receiver is not mobile RemoteIO')
            result['checks']['receiver-mobile-remoteio']=True
            job=plistlib.loads(d.run('cat '+PLIST).stdout.encode())
            if job.get('RunAtLoad') is not True or job.get('KeepAlive') is not True:raise RuntimeError('Boot/KeepAlive not configured')
            result['checks']['boot-and-keepalive-configured']=True
            no_app=d.run('test ! -d /Applications/AirFloat.app',check=False).returncode==0
            if not no_app:raise RuntimeError('Classic App still present')
            result['checks']['classic-app-removed']=True
            result.update(status='passed',final_state=final,actual_reboot_tested=False)
        except BaseException as error:
            # Roll back on any failure, including KeyError, StopIteration and Ctrl-C.
            result['error']=type(error).__name__+': '+str(error)
            if installed and previous_service:
                command('if [ -f '+remote+'/previous-ap2.conf ]; then cp -p '+remote+
                        '/previous-ap2.conf /var/mobile/Library/AirFloat/ap2.conf; fi','rollback-config',check=False)
                r=command('dpkg --force-confold -i '+remote+'/previous-service.deb','rollback-previous-service',check=False)
                result['rollback_service_restored']=r.returncode==0
                if r.returncode==0:
                    try:
                        ready();result['rollback_service_ready']=True
                    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as rollback_error:
                        result['rollback_service_error']=str(rollback_error)
            elif installed:
                command('dpkg -r '+PACKAGE,'rollback-service',check=False)
                command('if [ ! -f '+remote+'/previous-ap2.conf ]; then rm -f /var/mobile/Library/AirFloat/ap2.conf; fi; '
                        'rm -rf /var/log/airfloat6 /var/run/airfloat6','rollback-service-files',check=False)
            if removed:
                r=command('dpkg -i '+remote+'/previous-app.deb','rollback-app',check=False)
                result['rollback_app_restored']=r.returncode==0
                command('tar -xzf '+remote+'/AirFloat.app.tar.gz -C / && cp -p '+remote+
                        '/preferences.plist /var/mobile/Library/Preferences/com.tren.airfloat.plist',
                        'rollback-app-files',check=False)
                command('if [ -d '+remote+'/unmanaged-app-remainders ]; then mkdir -p /Applications/AirFloat.app && '
                        'cp -Rp '+remote+'/unmanaged-app-remainders/. /Applications/AirFloat.app/; fi','rollback-app-remainders',check=False)
            if not isinstance(error,Exception):raise
        finally:
            try:command('cat /var/log/airfloat6/service.log','service-final-log',check=False)
            except (OSError,subprocess.SubprocessError):pass
            (out/'report.json').write_text(json.dumps(result,indent=2)+'\n')
            if not a.control_socket:d.close()
    print(json.dumps(result,indent=2));print('Evidence: '+str(out));return 0 if result['status']=='passed' else 1


if __name__=='__main__':raise SystemExit(main())
