#!/usr/bin/env python3
"""Synthetic fixtures only; these do not constitute real device evidence."""
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('gate', ROOT / 'scripts/ap2/evaluate_gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def fixture():
    data = {
        'run': dict(run_id='synthetic-test-only', binary_sha256='a' * 64, status='machine-tests-completed-human-observation-required'),
        'system-mobile': dict(schema=1, test='system', sysname='Darwin', machine='iPhone5,2', product_version='6.1.4', uid=501),
        'clock-shm-mobile': dict(schema=1, test='clock-shm', passed=True, uid=501, clock='mach_absolute_time',
            snapshots_read=500, max_snapshot_age_ns=1_000_000, writer_reopened=True, incomplete_write_rejected=True,
            writer_restart_recovered=True, stale_object_protected=True, cleanup_verified=True),
        'observations': dict(run_id='synthetic-test-only', audible_44100=True, audible_48000=True,
            locked_during_audio=True, airfloat_ui_closed_during_audio=True),
    }
    for name, drop in [('ports-root', False), ('ports-drop-mobile', True)]:
        data[name] = dict(schema=1, test='ports', passed=True, base_port=319, initial_uid=0,
            uid=501 if drop else 0, drop_mobile=drop, drop_errno=0,
            bindings=[dict(family=f, port=p, errno=0, exclusive=True) for f in ('ipv4', 'ipv6') for p in (319, 320)])
    for rate in (44100, 48000):
        data['audio-' + str(rate)] = dict(schema=1, test='audio', passed=True, completion='completed', uid=501,
            requested_rate=rate, requested_seconds=180, elapsed_seconds=180, rendered_frames=rate*180,
            valid_render_host_time=True, clock="mach_absolute_time", last_render_host_ns=1_000_000_000, interruptions=0, max_progress_stall_ns=150_000_000,
            last_routes=[dict(type='Headphones')])
    return data


class GateTests(unittest.TestCase):
    def evaluate(self, data):
        with tempfile.TemporaryDirectory() as tmp:
            for name, value in data.items():
                (Path(tmp) / (name + '.json')).write_text(json.dumps(value))
            return gate.evaluate(tmp)

    def test_empty_never_passes(self):
        self.assertEqual(self.evaluate({})['status'], 'pending')

    def test_unreachable_device_is_pending_not_hardware_failure(self):
        self.assertEqual(self.evaluate({'run': dict(run_id='offline', status='incomplete')})['status'], 'pending')

    def test_complete_synthetic_fixture(self):
        result = self.evaluate(fixture())
        self.assertEqual(result['status'], 'passed')
        self.assertFalse(result['airplay2_implemented'])
        self.assertFalse(result['multiroom_verified'])

    def test_host_results_do_not_count(self):
        data = fixture(); data['system-mobile']['machine'] = 'arm64'
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_root_audio_does_not_count(self):
        data = fixture(); data['audio-48000']['uid'] = 0
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_classic_playback_does_not_count(self):
        data = fixture(); data['audio-48000']['test'] = 'raop'
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_too_short_audio_does_not_count(self):
        data = fixture(); data['audio-48000']['requested_seconds'] = 10
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_running_is_not_completed(self):
        data = fixture(); data['audio-44100']['completion'] = 'running'
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_human_observation_is_required(self):
        data = fixture(); del data['observations']
        self.assertEqual(self.evaluate(data)['status'], 'pending')

    def test_unconfirmed_lock_screen_is_pending(self):
        data = fixture(); data['observations']['locked_during_audio'] = False
        self.assertEqual(self.evaluate(data)['status'], 'pending')

    def test_observations_cannot_be_reused(self):
        data = fixture(); data['observations']['run_id'] = 'old-test'
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_port_conflict_is_failure(self):
        data = fixture(); data['ports-root']['bindings'][0]['errno'] = 48
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_random_host_ports_do_not_count(self):
        data = fixture(); data['ports-root']['base_port'] = 0
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_incomplete_run_cannot_pass_with_leftover_reports(self):
        data = fixture(); data['run']['status'] = 'incomplete'
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_failed_cleanup_blocks_progress(self):
        data = fixture(); data['run']['cleanup_required'] = ['probe.plist']
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_torn_write_is_failure(self):
        data = fixture(); data['clock-shm-mobile']['incomplete_write_rejected'] = False
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_bluetooth_is_out_of_scope(self):
        data = fixture(); data['audio-48000']['last_routes'] = [dict(type='BluetoothA2DPOutput')]
        self.assertEqual(self.evaluate(data)['status'], 'failed')

    def test_bad_json_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'run.json').write_text('{not-json')
            self.assertEqual(gate.evaluate(tmp)['status'], 'failed')


if __name__ == '__main__':
    unittest.main(verbosity=2)
