#!/usr/bin/env python3
"""Exercise deployment orchestration with a fake SSH device, never real hardware."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import plistlib
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('runner', HERE.parents[1] / 'scripts/ap2/run_device.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
spec2 = importlib.util.spec_from_file_location('fixtures', HERE / 'test_gate.py')
fixtures = importlib.util.module_from_spec(spec2)
spec2.loader.exec_module(fixtures)


class FakeDevice:
    instances = []
    machine = 'iPhone5,2'
    failure = None

    def __init__(self, *args):
        self.calls = []
        self.copies = {}
        self.results = {}
        self.closed = False
        self.instances.append(self)

    def copy(self, local, remote):
        self.copies[remote] = Path(local).read_bytes()

    def close(self):
        self.closed = True

    def run(self, command, check=True, timeout=40):
        self.calls.append(command)
        if command.startswith('cat /System/'):
            text = plistlib.dumps(dict(ProductVersion='6.1.4')).decode() + '\n' + self.machine + '\n'
            return subprocess.CompletedProcess(command, 0, text, '')
        if command.startswith('shasum '):
            return subprocess.CompletedProcess(command, 0, 'a'*64 + '  probe\n', '')
        if command.startswith('su mobile -c '):
            body = shlex.split(command)[-1]
        else:
            body = command
        if body.startswith(runner.PROBE + ' '):
            parts = shlex.split(body)
            filename = Path(parts[parts.index('--result')+1]).stem
            value = fixtures.fixture()[filename]
            if filename == self.failure:
                value['passed'] = False
            self.results[filename] = value
            return subprocess.CompletedProcess(command, 1 if filename == self.failure else 0, '', '')
        if command.startswith('launchctl load '):
            path = shlex.split(command)[-1]
            plist = plistlib.loads(self.copies[path])
            filename = Path(plist['ProgramArguments'][-1]).stem
            value = fixtures.fixture()[filename]
            if filename == self.failure:
                value['passed'] = False
                value['completion'] = 'failed'
            self.results[filename] = value
        if command.startswith('cat '):
            filename = Path(shlex.split(command)[-1]).stem
            if filename in self.results:
                return subprocess.CompletedProcess(command, 0, json.dumps(self.results[filename]), '')
            return subprocess.CompletedProcess(command, 1, '', 'not present')
        return subprocess.CompletedProcess(command, 0, '', '')


class RunnerTests(unittest.TestCase):
    def exercise(self, machine='iPhone5,2', failure=None):
        FakeDevice.machine = machine
        FakeDevice.failure = failure
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            package = root / 'synthetic.deb'
            package.write_bytes(b'not-a-real-package: fake-device-unit-test-only')
            with patch.object(runner, 'ROOT', root), patch.object(runner, 'Device', FakeDevice), \
                 patch.object(runner, 'validate', return_value={'binary_sha256': 'a'*64}), patch.object(runner.time, 'sleep'), patch.object(sys, 'argv', ['run_device.py', '--host', 'test-device', '--package', str(package)]), \
                 contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = runner.main()
            out = next((root / 'build/ap2-probe-device').iterdir())
            gate = json.loads((out / 'gate.json').read_text())
            observations = json.loads((out / 'observations.json').read_text())
            return code, gate, observations, FakeDevice.instances[-1]

    def test_success_requires_human_and_unloads_both_jobs(self):
        code, gate, observations, device = self.exercise()
        self.assertEqual(code, 2)
        self.assertEqual(gate['status'], 'pending')
        self.assertIsNone(observations['locked_during_audio'])
        self.assertEqual(sum(c.startswith('launchctl load ') for c in device.calls), 2)
        self.assertEqual(sum(c.startswith('launchctl unload ') for c in device.calls), 2)
        self.assertTrue(device.closed)

    def test_wrong_device_no_install_or_launch(self):
        code, gate, _, device = self.exercise(machine='iPhone16,1')
        self.assertEqual(code, 2)
        self.assertEqual(gate['status'], 'pending')
        self.assertEqual(device.copies, {})
        self.assertFalse(any('dpkg -i' in c or 'launchctl load ' in c for c in device.calls))

    def test_port_failure_stops_before_audio(self):
        code, gate, _, device = self.exercise(failure='ports-root')
        self.assertEqual(code, 1)
        self.assertEqual(gate['status'], 'failed')
        self.assertFalse(any(c.startswith('launchctl load ') for c in device.calls))

    def test_failed_audio_job_is_unloaded(self):
        code, gate, _, device = self.exercise(failure='audio-44100')
        self.assertEqual(code, 1)
        self.assertEqual(gate['status'], 'failed')
        self.assertEqual(sum(c.startswith('launchctl load ') for c in device.calls), 1)
        self.assertEqual(sum(c.startswith('launchctl unload ') for c in device.calls), 1)
        self.assertTrue(device.closed)


if __name__ == '__main__':
    unittest.main(verbosity=2)
