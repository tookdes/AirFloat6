#!/usr/bin/env python3
"""Evaluate Stage A evidence. Missing device/human evidence NEVER passes the gate."""
import argparse
import json
from pathlib import Path


def evaluate(directory):
    directory = Path(directory)
    failures, pending, checks = [], [], {}

    def read(name):
        path = directory / (name + '.json')
        if not path.exists():
            pending.append('missing:' + path.name)
            return None
        try:
            value = json.loads(path.read_text())
            if not isinstance(value, dict):
                raise ValueError('expected object')
            return value
        except (ValueError, OSError) as error:
            failures.append('invalid:' + path.name + ':' + str(error))
            return None

    def require(name, condition):
        checks[name] = bool(condition)
        if not condition:
            failures.append(name)

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    run = read('run')
    if run is not None and not run.get('binary_sha256') and run.get('status') in ('not-connected', 'incomplete'):
        pending.append('device_binary_not_verified')
    elif run is not None:
        require('device_run_identity', isinstance(run.get('run_id'), str) and bool(run['run_id']) and
                isinstance(run.get('binary_sha256'), str) and len(run['binary_sha256']) == 64 and
                run.get('status') == 'machine-tests-completed-human-observation-required' and not run.get('cleanup_required'))
    system = read('system-mobile')
    if system is not None:
        require('target_is_ios6_iphone5_mobile', system.get('schema') == 1 and system.get('test') == 'system' and
                system.get('machine') in ('iPhone5,1', 'iPhone5,2') and system.get('sysname') == 'Darwin' and
                str(system.get('product_version', '')).startswith('6.') and system.get('uid') == 501)
    for name, drop in [('ports-root', False), ('ports-drop-mobile', True)]:
        result = read(name)
        if result is None:
            continue
        bindings = result.get('bindings', [])
        expected = {(family, port) for family in ('ipv4', 'ipv6') for port in (319, 320)}
        actual = {(b.get('family'), b.get('port')) for b in bindings if isinstance(b, dict)} if isinstance(bindings, list) else set()
        require(name, result.get('schema') == 1 and result.get('test') == 'ports' and
                result.get('passed') is True and result.get('base_port') == 319 and
                result.get('initial_uid') == 0 and result.get('uid') == (501 if drop else 0) and
                result.get('drop_mobile') is drop and result.get('drop_errno') == 0 and
                actual == expected and isinstance(bindings, list) and len(bindings) == 4 and
                all(isinstance(b, dict) and b.get('errno') == 0 and b.get('exclusive') is True for b in bindings))
    shm = read('clock-shm-mobile')
    if shm is not None:
        require('cross_process_monotonic_clock_and_recovery', shm.get('schema') == 1 and shm.get('test') == 'clock-shm' and
                shm.get('passed') is True and shm.get('uid') == 501 and shm.get('clock') == 'mach_absolute_time' and
                number(shm.get('snapshots_read')) and shm['snapshots_read'] > 100 and
                number(shm.get('max_snapshot_age_ns')) and 0 <= shm['max_snapshot_age_ns'] < 2_000_000_000 and
                all(shm.get(key) is True for key in ('writer_reopened', 'incomplete_write_rejected',
                    'writer_restart_recovered', 'stale_object_protected', 'cleanup_verified')))
    for rate in (44100, 48000):
        result = read('audio-' + str(rate))
        if result is None:
            continue
        seconds = result.get('requested_seconds')
        frames, elapsed = result.get('rendered_frames'), result.get('elapsed_seconds')
        routes = result.get('last_routes', [])
        require('launchd_mobile_audio_' + str(rate), result.get('schema') == 1 and result.get('test') == 'audio' and
                result.get('passed') is True and result.get('completion') == 'completed' and result.get('uid') == 501 and
                result.get('requested_rate') == rate and number(seconds) and seconds >= 180 and
                number(elapsed) and elapsed >= seconds and number(frames) and frames >= rate * seconds * .8 and
                result.get('valid_render_host_time') is True and result.get('clock') == 'mach_absolute_time' and
                number(result.get('last_render_host_ns')) and result['last_render_host_ns'] > 0 and
                result.get('interruptions') == 0 and
                number(result.get('max_progress_stall_ns')) and result['max_progress_stall_ns'] <= 1_000_000_000 and
                isinstance(routes, list) and bool(routes) and
                all(isinstance(r, dict) and r.get('type') in ('Speaker', 'Headphones', 'Receiver', 'LineOut', 'USBAudio') for r in routes))
    human = read('observations')
    if human is not None:
        if run is None or human.get('run_id') != run.get('run_id'):
            failures.append('human_observations_run_id_mismatch')
        for key in ('audible_44100', 'audible_48000', 'locked_during_audio', 'airfloat_ui_closed_during_audio'):
            if human.get(key) is not True:
                pending.append('human:' + key)
    status = 'failed' if failures else 'pending' if pending else 'passed'
    return dict(schema=1, milestone='A', status=status, can_start_stage_b=status == 'passed',
                checks=checks, failures=failures, pending=pending,
                airplay2_implemented=False, multiroom_verified=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    result = evaluate(args.directory)
    text = json.dumps(result, indent=2, ensure_ascii=False) + '\n'
    if args.output:
        args.output.write_text(text)
    print(text, end='')
    return {'passed': 0, 'failed': 1, 'pending': 2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
