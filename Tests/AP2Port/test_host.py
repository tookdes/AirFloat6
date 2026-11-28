#!/usr/bin/env python3
"""Exercise port clock arithmetic and real diagnostic-child lifetime behavior."""
from pathlib import Path
import signal
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]


def main():
    with tempfile.TemporaryDirectory(prefix='af6-port-tests-') as temp:
        def compile_test(source, name, extra=()):
            binary = str(Path(temp) / name)
            subprocess.run(['clang', '-std=gnu99', '-O1', '-g', '-fsanitize=address,undefined',
                            '-I', str(ROOT / 'ports/ios6'), str(ROOT / source), *extra, '-o', binary], check=True)
            return binary
        clock = compile_test('Tests/AP2Port/test_clock.c', 'clock')
        subprocess.run([clock], check=True)
        ringbuf = compile_test('Tests/AP2Port/test_ringbuf.c', 'ringbuf')
        subprocess.run([ringbuf], check=True)
        remoteio = compile_test('Tests/AP2Port/test_remoteio.c', 'remoteio', ('-framework', 'CoreFoundation'))
        subprocess.run([remoteio], check=True)
        sockets = compile_test('Diagnostics/AP2Port/socket_smoke.c', 'sockets')
        subprocess.run([sockets], check=True)
        bounded = compile_test('Diagnostics/AP2Port/run_bounded.c', 'bounded')
        for args, expected in [(['2', '/usr/bin/true'], 0), (['2', '/usr/bin/false'], 1),
                               (['1', '/bin/sleep', '5'], 124)]:
            result = subprocess.run([bounded, *args], timeout=4)
            assert result.returncode == expected, (args, result.returncode)
        process = subprocess.Popen([bounded, '10', '/bin/sleep', '20'])
        try:
            time.sleep(0.2); process.send_signal(signal.SIGTERM)
            assert process.wait(timeout=3) == 0
        finally:
            if process.poll() is None:
                process.terminate(); process.wait(timeout=3)
        subprocess.run(['python3', str(ROOT / 'Tests/AP2Port/test_stage_c_gate.py')], check=True)
        print('PASS: bounded child success, failure, deadline, and cancellation cleanup')


if __name__ == '__main__':
    main()
