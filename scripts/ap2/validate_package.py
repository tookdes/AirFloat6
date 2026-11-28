#!/usr/bin/env python3
"""Audit exact .deb members without assuming gzip/xz/lzma or extracting onto disk."""
import gzip
import hashlib
import io
import json
import lzma
from pathlib import Path
import subprocess
import sys
import tarfile


def validate(path):
    members = subprocess.check_output(['ar', 't', str(path)], text=True).splitlines()
    payloads = {}
    for prefix in ('control.tar', 'data.tar'):
        candidates = [m for m in members if m.startswith(prefix)]
        if len(candidates) != 1:
            raise ValueError('Expected exactly one ' + prefix)
        name = candidates[0]
        if name.endswith('.xz'):
            raise ValueError('iOS 6 diagnostic package must not require xz')
        raw = subprocess.check_output(['ar', 'p', str(path), name])
        if name.endswith('.gz'):
            raw = gzip.decompress(raw)
        elif name.endswith('.lzma'):
            raw = lzma.decompress(raw, format=lzma.FORMAT_ALONE)
        with tarfile.open(fileobj=io.BytesIO(raw), mode='r:') as archive:
            files = {}
            for entry in archive.getmembers():
                if entry.isdir():
                    continue
                if not entry.isfile():
                    raise ValueError('Unexpected link/special entry: ' + entry.name)
                filename = entry.name.removeprefix('./')
                if filename.startswith('/') or '..' in Path(filename).parts:
                    raise ValueError('Unsafe package path')
                if filename in files:
                    raise ValueError('Duplicate package path: ' + filename)
                files[filename] = archive.extractfile(entry).read()
            payloads[prefix] = files
    allowed = {'usr/local/libexec/airfloat-ap2-probe'}
    if set(payloads['data.tar']) != allowed:
        raise ValueError('Unexpected payload: ' + repr(list(payloads['data.tar'])))
    if set(payloads['control.tar']) != {'control'}:
        raise ValueError('Diagnostic package must have no maintainer scripts')
    control = payloads['control.tar']['control'].decode()
    if 'Package: com.tren.airfloat.ap2-probe\n' not in control:
        raise ValueError('Refusing an existing AirFloat receiver package')
    if 'Architecture: iphoneos-arm\n' not in control:
        raise ValueError('Incorrect package architecture')
    return dict(package=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                members=members, files=sorted(allowed), diagnostic_only=True, receiver_installed=False,
                binary_sha256=hashlib.sha256(payloads['data.tar']['usr/local/libexec/airfloat-ap2-probe']).hexdigest())


if __name__ == '__main__':
    print(json.dumps(validate(Path(sys.argv[1])), indent=2))
