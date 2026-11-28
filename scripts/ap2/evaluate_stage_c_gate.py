#!/usr/bin/env python3
"""Fail-closed Stage C gate: authenticated AP2, decoded audio, real RemoteIO progress."""
import argparse
import json
import math
from pathlib import Path
import re

HUMAN_FIELDS = ('ap2_paired_from_sender', 'audible_music_on_device',
                'no_severe_distortion_or_dropouts', 'locked_screen_playback_persisted')
BINARIES = ('nqptp', 'shairport-sync', 'af6-run-bounded', 'af6-nqptp-smoke')


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def evaluate(report_dir):
    base = Path(report_dir); failures = []; pending = []; checks = {}
    def read(name):
        try:
            return json.loads((base / name).read_text())
        except FileNotFoundError:
            pending.append('missing:' + name)
        except (ValueError, OSError):
            failures.append('invalid:' + name)
        return None
    def check(name, value):
        checks[name] = bool(value)
        if not value: failures.append(name)
    run = read('report.json')
    obs = read('observations.json')
    host_audit = read('host-audit.json')
    samples = []
    try:
        for line in (base / 'audio-status.jsonl').read_text().splitlines():
            if line.strip(): samples.append(json.loads(line))
    except FileNotFoundError:
        pending.append('missing:audio-status.jsonl')
    except (ValueError, OSError): failures.append('invalid:audio-status.jsonl')
    run_id = run.get('run_id') if isinstance(run, dict) else None
    if run is not None and not isinstance(run, dict): failures.append('invalid:report.json')
    if obs is not None and not isinstance(obs, dict): failures.append('invalid:observations.json')
    if host_audit is not None and not isinstance(host_audit, dict): failures.append('invalid:host-audit.json')
    if isinstance(run, dict):
        check('device_identity_ios6_iphone5', run.get('machine') in ('iPhone5,1','iPhone5,2') and
              str(run.get('product_version', '')).startswith('6.'))
        check('completed_collection', run.get('schema') == 1 and run.get('milestone') == 'C' and
              run.get('status') == 'collected' and not run.get('error') and not run.get('cleanup_required') and
              not run.get('blocking_issues') and
              isinstance(run_id, str) and bool(re.fullmatch(r'\d{8}T\d{6}Z-[0-9a-f]{6}', run_id)))
        hashes = run.get('binaries', {}); audited = run.get('audited_binaries', {})
        check('audited_uploaded_binary_identity', all(isinstance(hashes.get(n), str) and
              re.fullmatch('[0-9a-f]{64}', hashes[n]) and hashes[n] == audited.get(n) for n in BINARIES))
        if isinstance(host_audit, dict):
            artifacts = {a.get('name'): a.get('sha256') for a in host_audit.get('artifacts', []) if isinstance(a, dict)}
            check('host_artifact_audit', host_audit.get('host_audit') == 'passed' and not host_audit.get('errors')
                  and all(artifacts.get(n) == hashes.get(n) for n in BINARIES))
        machine = run.get('checks', {})
        for name in ['shairport-sync-version', 'nqptp-root-to-mobile', 'shairport-ap2-coreaudio-info',
                     'shared-memory-cleanup', 'temporary-jobs-unloaded']:
            check(name, machine.get(name) is True)
    valid = []
    for s in samples:
        if not isinstance(s, dict) or s.get('schema') != 1 or s.get('run_id') != run_id:
            failures.append('status_identity_mismatch'); continue
        if s.get('uid') != 501 or s.get('backend') != 'remoteio':
            failures.append('status_not_mobile_remoteio'); continue
        fields = ['now_ns','render_host_ns','rate','rendered_frames','rendered_timed_frames',
                  'input_timed_frames','master_id','clock_sample_ns','clock_updates',
                  'malformed_callbacks','start_errors','write_timeouts','hardware_latency_seconds']
        if not all(number(s.get(k)) for k in fields):
            failures.append('invalid_audio_measurement'); continue
        if any(s[k] for k in ['malformed_callbacks','start_errors','write_timeouts']):
            failures.append('audio_backend_error')
        if s['rendered_timed_frames'] > s['input_timed_frames']:
            failures.append('impossible_rendered_frame_count')
        if (s.get('running') is True and s.get('route_valid') is True and s.get('latency_valid') is True
                and s.get('timestamp_valid') is True and s['rate'] in (44100,48000)
                and s['render_host_ns'] > 0 and abs(s['now_ns'] - s['render_host_ns']) < 2_000_000_000
                and s['hardware_latency_seconds'] < 1): valid.append(s)
    seconds = 0.0; progress = 0; ptp_samples = set(); authenticated = set(); classic = False
    for s in valid:
        if s['master_id'] and 0 <= s['now_ns'] - s['clock_sample_ns'] < 2_000_000_000:
            ptp_samples.add(s['clock_sample_ns'])
        connections = s.get('connections', [])
        if not isinstance(connections, list): failures.append('invalid_connection_evidence'); continue
        for c in connections:
            if not isinstance(c, dict): failures.append('invalid_connection_evidence'); continue
            classic |= bool(c.get('classic_decoded_frames'))
            if (type(c.get('id')) is int and c['id'] >= 0 and
                    all(number(c.get(k)) and c[k] > 0 for k in ['auth_ok','decrypted_packets','decoded_frames'])):
                authenticated.add(c.get('id'))
    for a, b in zip(valid, valid[1:]):
        dt = (b['now_ns'] - a['now_ns']) / 1e9
        df = b['rendered_timed_frames'] - a['rendered_timed_frames']
        if dt < 0 or df < 0: failures.append('nonmonotonic_audio_measurement'); continue
        if a['rate'] == b['rate'] and 0 < dt <= 3 and df > 0:
            if df > (dt + 0.2) * a['rate']: failures.append('implausible_audio_rate'); continue
            seconds += df / a['rate']; progress += 1
    if not samples or not any(s.get('connections') for s in samples if isinstance(s, dict)):
        pending.append('live_audio_evidence_required')
    else:
        check('authenticated_ap2_decrypt_and_decode_same_connection', bool(authenticated) and not classic)
        check('remoteio_timed_audio_progress_10_seconds', seconds >= 10 and progress >= 3)
        check('fresh_active_ptp_updates', len(ptp_samples) >= 2)
    for field in HUMAN_FIELDS:
        value = obs.get(field) if isinstance(obs, dict) and obs.get('run_id') == run_id else None
        if value is None: pending.append('human:' + field)
        else: check('human:' + field, value is True)
    status = 'failed' if failures else 'pending' if pending else 'passed'
    return dict(schema=1, milestone='C', run_id=run_id, status=status,
                can_start_stage_d=status == 'passed', checks=checks,
                rendered_timed_seconds=round(seconds,3), failures=sorted(set(failures)),
                pending=sorted(set(pending)), airplay2_verified=status == 'passed', multiroom_verified=False,
                latency_calibrated=False)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('report_dir',type=Path);p.add_argument('--output',type=Path)
    a=p.parse_args();result=evaluate(a.report_dir);text=json.dumps(result,indent=2,ensure_ascii=False)+'\n'
    if a.output:a.output.write_text(text)
    print(text,end='');return {'passed':0,'failed':1,'pending':2}[result['status']]

if __name__ == '__main__':raise SystemExit(main())
