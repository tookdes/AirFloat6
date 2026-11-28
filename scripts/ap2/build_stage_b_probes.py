#!/usr/bin/env python3
"""Build the bounded, non-audio Stage B device checks."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess
from build_stage_b import ROOT, PORT, environment, run, sha


def probe_inputs(base):
    return {'recipe': sha(Path(__file__)),
            'sources': {str(p.relative_to(ROOT)): sha(p) for p in sorted((ROOT / 'Diagnostics/AP2Port').glob('*.c'))},
            'headers': {str(p.relative_to(PORT)): sha(p) for p in sorted(PORT.rglob('*.h'))},
            'nqptp_header': sha(base / 'work/nqptp/nqptp-shm-structures.h'),
            'libraries': {p.name: sha(p) for p in sorted((base / 'sysroot/lib').glob('*.a'))}}


def build_probes(base):
    env, _ = environment(base)
    prefix = base / 'sysroot'
    dest = base / 'bin'; dest.mkdir(exist_ok=True)
    logs = base / 'logs'; logs.mkdir(exist_ok=True)
    packages = ['popt', 'libconfig', 'libplist-2.0', 'libsodium', 'libgcrypt',
                'libavformat', 'libavcodec', 'libswresample', 'libavutil']
    libs = subprocess.check_output(['pkg-config', '--static', '--libs', *packages], env=env, text=True)
    specs = {
        'af6-dependency-smoke': ('dependency_smoke.c', shlex.split(libs) +
                               ['-lmbedtls', '-lmbedx509', '-lmbedcrypto']),
        'af6-nqptp-smoke': ('nqptp_smoke.c', []),
        'af6-run-bounded': ('run_bounded.c', []),
        'af6-socket-smoke': ('socket_smoke.c', []),
    }
    receipts = base / 'receipts'; receipts.mkdir(exist_ok=True)
    record = receipts / 'probes.json'; record.unlink(missing_ok=True)
    with (logs / 'probes.log').open('w') as log:
        for name, (source, extra) in specs.items():
            run([env['CC'], *shlex.split(env['CFLAGS']), *shlex.split(env['CPPFLAGS']),
                 '-I' + str(base / 'work/nqptp'), ROOT / 'Diagnostics/AP2Port' / source,
                 *shlex.split(env['LDFLAGS']), *extra, '-lgcc_s.1', '-o', dest / name], ROOT, env, log)
            run(['ldid', '-S', dest / name], ROOT, env, log)
            print('Built ' + name, flush=True)
    record.write_text(json.dumps({'inputs': probe_inputs(base),
                                  'outputs': {n: sha(dest / n) for n in specs}}, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_dir', nargs='?', type=Path, default=ROOT / 'build/stage-b')
    build_probes(parser.parse_args().build_dir.resolve())
