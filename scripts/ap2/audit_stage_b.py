#!/usr/bin/env python3
"""Audit target artifacts, retaining all evidence; never implies a device pass."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from build_stage_b import ARTIFACTS, inputs, sha
from build_stage_b_probes import probe_inputs

LIBRARIES = ['libmbedtls.a', 'libmbedx509.a', 'libmbedcrypto.a', 'libpopt.a',
             'libconfig.a', 'libplist-2.0.a', 'libsodium.a', 'libgpg-error.a',
             'libgcrypt.a', 'libavutil.a', 'libavcodec.a', 'libavformat.a', 'libswresample.a']
PROGRAMS = ['nqptp', 'shairport-sync', 'af6-dependency-smoke', 'af6-nqptp-smoke', 'af6-run-bounded', 'af6-socket-smoke']
FORBIDDEN = re.compile(r'_(?:clock_gettime(?:_nsec_np)?|getentropy|getrandom|aligned_alloc|memset_s|'
                       r'explicit_bzero|os_unfair_lock_\w+|mach_continuous_time|'
                       r'AudioObjectGetPropertyData|AudioConvertHostTimeToNanos|AudioGetCurrentHostTime)\b|'
                       r'___(?:atomic_\w+|chkstk_darwin)\b')


def output(*cmd):
    return subprocess.check_output(cmd, text=True, stderr=subprocess.STDOUT)


def audit(base):
    evidence = base / 'audit'; evidence.mkdir(parents=True, exist_ok=True)
    results = []; errors = []
    probe_receipt = base / 'receipts/probes.json'
    if not probe_receipt.exists():
        errors.append('missing successful probe build receipt')
    else:
        record = json.loads(probe_receipt.read_text())
        if record.get('inputs') != probe_inputs(base):
            errors.append('probe inputs changed; rebuild probes')
        for name in PROGRAMS[2:]:
            path = base / 'bin' / name
            if not path.exists() or record.get('outputs', {}).get(name) != sha(path):
                errors.append('probe artifact differs from build receipt: ' + name)
    for name, paths in ARTIFACTS.items():
        receipt = base / 'receipts' / (name + '.json')
        if not receipt.exists():
            errors.append('missing successful build receipt: ' + name)
            continue
        record = json.loads(receipt.read_text())
        if record.get('inputs') != inputs(name):
            errors.append('build inputs changed; rebuild ' + name)
        for path in paths:
            if not (base / path).is_file() or record.get('outputs', {}).get(path) != sha(base / path):
                errors.append('artifact differs from successful build receipt: ' + path)
    libraries = sorted(set([base / 'sysroot/lib' / n for n in LIBRARIES]) |
                       set((base / 'sysroot/lib').glob('*.a')))
    for path in (libraries +
                 [base / 'bin' / n for n in PROGRAMS]):
        entry = {'name': path.name, 'errors': []}
        if not path.is_file():
            entry['errors'].append('missing artifact')
        else:
            entry['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
            arch = output('lipo', '-archs', str(path)).strip()
            entry['architectures'] = arch
            if arch != 'armv7': entry['errors'].append('architecture is not exclusively armv7')
            loads = output('otool', '-l', str(path))
            symbols = output('nm', '-u', str(path))
            (evidence / (path.name + '.loads.txt')).write_text(loads)
            (evidence / (path.name + '.undefined.txt')).write_text(symbols)
            versions = re.findall(r'cmd LC_VERSION_MIN_IPHONEOS\s+cmdsize \d+\s+version (\S+)', loads)
            entry['minimum_ios_versions'] = sorted(set(versions))
            if not versions or any(v not in ['6.0', '6.0.0'] for v in versions):
                entry['errors'].append('missing / unexpected minimum iOS version')
            if path.suffix == '.a' and len(re.findall(r'\):\n', loads)) != len(versions):
                entry['errors'].append('an archive member lacks an iOS minimum version command')
            if re.search(r'cmd LC_(?:VERSION_MIN_MACOSX|VERSION_MIN_IPHONESIMULATOR|BUILD_VERSION)', loads):
                entry['errors'].append('unexpected platform load command')
            bad = sorted(set(FORBIDDEN.findall(symbols)))
            if bad: entry['errors'].append('unavailable runtime symbols: ' + ', '.join(bad))
            if path.suffix != '.a':
                header = output('otool', '-hv', str(path))
                if not re.search(r'\bPIE\b', header): entry['errors'].append('executable is not PIE')
                deps = output('otool', '-L', str(path))
                (evidence / (path.name + '.dependencies.txt')).write_text(deps)
                deps = [line.strip().split(' (')[0] for line in deps.splitlines()[1:]]
                entry['dynamic_dependencies'] = deps
                allowed = {'/usr/lib/libSystem.B.dylib', '/usr/lib/libgcc_s.1.dylib',
                           '/usr/lib/libdns_sd.dylib', '/usr/lib/libz.1.dylib', '/usr/lib/libiconv.2.dylib'}
                allowed.update('/System/Library/Frameworks/' + n + '.framework/' + n
                               for n in ['AudioToolbox', 'CoreAudio', 'CoreFoundation', 'CoreMedia', 'CoreVideo'])
                if any(dep not in allowed for dep in deps):
                    entry['errors'].append('unexpected dynamic dependency')
        results.append(entry)
        errors.extend(path.name + ': ' + error for error in entry['errors'])
    for path in (base / 'sysroot').rglob('*.dylib'):
        errors.append('unexpected target shared library: ' + str(path))
    # Fixed upstream shared-memory ABI must remain identical between both peers.
    nq = base / 'work/nqptp/nqptp-shm-structures.h'
    sp = base / 'work/shairport-sync/nqptp-shm-structures.h'
    if not nq.exists() or not sp.exists() or nq.read_bytes() != sp.read_bytes():
        errors.append('NQPTP / Shairport shared-memory headers differ or are missing')
    result = {'schema': 1, 'milestone': 'B', 'host_audit': 'failed' if errors else 'passed',
              'artifacts': results, 'errors': errors, 'device_load': 'pending',
              'airplay2_verified': False, 'multiroom_verified': False}
    (evidence / 'report.json').write_text(json.dumps(result, indent=2) + '\n')
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('build_dir', type=Path)
    result = audit(parser.parse_args().build_dir.resolve())
    print(json.dumps(result, indent=2))
    raise SystemExit(bool(result['errors']))
