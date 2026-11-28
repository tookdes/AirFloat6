#!/usr/bin/env python3
"""Pinned, isolated ARMv7 / iOS 6 build. Never installs or starts device services."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tarfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
PORT = ROOT / 'ports/ios6'
LOCK = json.loads((PORT / 'sources.lock.json').read_text())
ORDER = ['nqptp', 'mbedtls', 'popt', 'libconfig', 'libplist', 'libsodium',
         'libgpg-error', 'libgcrypt', 'ffmpeg', 'shairport-sync']
ARTIFACTS = {
    'nqptp': ['bin/nqptp'], 'shairport-sync': ['bin/shairport-sync'],
    'mbedtls': ['sysroot/lib/lib' + n + '.a' for n in ['mbedtls', 'mbedx509', 'mbedcrypto', 'everest', 'p256m']],
    'popt': ['sysroot/lib/libpopt.a'], 'libconfig': ['sysroot/lib/libconfig.a'],
    'libplist': ['sysroot/lib/libplist-2.0.a'], 'libsodium': ['sysroot/lib/libsodium.a'],
    'libgpg-error': ['sysroot/lib/libgpg-error.a'], 'libgcrypt': ['sysroot/lib/libgcrypt.a'],
    'ffmpeg': ['sysroot/lib/lib' + n + '.a' for n in ['avformat', 'avcodec', 'avutil', 'swresample']],
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(name):
    patch = PORT / 'patches' / (name + '.patch')
    return {'source': LOCK[name], 'recipe_sha256': sha(Path(__file__)),
            'patch_sha256': sha(patch) if patch.exists() else None,
            'platform_headers': {str(p.relative_to(PORT)): sha(p) for p in sorted(PORT.rglob('*.h'))}}


def receipt(name, base, env, sdk):
    source = base / 'work' / name
    notices = base / 'licenses' / name
    for path in source.rglob('*'):
        if path.is_file() and path.name.upper().startswith(('COPYING', 'LICENSE', 'LICENCE', 'NOTICE')):
            dest = notices / path.relative_to(source)
            dest.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(path, dest)
    value = {'inputs': inputs(name), 'sdk': str(sdk),
             'flags': {k: env[k] for k in ['CFLAGS', 'CPPFLAGS', 'LDFLAGS']},
             'outputs': {p: sha(base / p) for p in ARTIFACTS[name]}}
    (base / 'receipts' / (name + '.json')).write_text(json.dumps(value, indent=2) + '\n')


def run(args, cwd, env, log):
    log.write('\n$ ' + shlex.join(map(str, args)) + '\n'); log.flush()
    subprocess.run(list(map(str, args)), cwd=cwd, env=env, stdout=log,
                   stderr=subprocess.STDOUT, check=True)


def prepare(name, base, env, log):
    item = LOCK[name]
    archive = base / 'downloads' / item['archive']
    archive.parent.mkdir(parents=True, exist_ok=True)
    cached = ROOT / 'build/stage-b/downloads' / item['archive']
    if not archive.exists() and cached.is_file() and cached != archive:
        shutil.copy2(cached, archive)
    if not archive.exists():
        partial = archive.with_suffix(archive.suffix + '.partial')
        with urllib.request.urlopen(item['url'], timeout=120) as response, partial.open('wb') as out:
            shutil.copyfileobj(response, out)
        partial.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != item['sha256']:
        raise ValueError('Source checksum mismatch: ' + name)
    dest = base / 'work' / name
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    with tarfile.open(archive) as tar:
        for member in tar.getmembers():
            parts = member.name.split('/', 1)
            if len(parts) == 2 and parts[1]:
                member.name = parts[1]
                tar.extract(member, dest, filter='data')
    patch = PORT / 'patches' / (name + '.patch')
    if patch.exists():
        run(['patch', '-p1', '-i', patch], dest, env, log)
    return dest


def environment(base):
    theos = Path(os.environ.get('THEOS', '/Volumes/Optane/theos'))
    sdk = Path(os.environ.get('IOS6_SDK', str(theos / 'sdks/iPhoneOS10.3.sdk')))
    if not (sdk / 'usr/include/stdio.h').exists():
        raise ValueError('Set IOS6_SDK to the iPhoneOS 10.3 SDK')
    bindir = base / 'toolchain'; bindir.mkdir(parents=True, exist_ok=True)
    for tool in ['clang', 'clang++']:
        compiler = subprocess.check_output(['xcrun', '--find', tool], text=True).strip()
        wrapper = bindir / tool
        wrapper.write_text('#!/bin/sh\nexec ' + shlex.join([compiler, '-arch', 'armv7',
            '-isysroot', str(sdk), '-miphoneos-version-min=6.0']) + ' "$@"\n')
        wrapper.chmod(0o755)
    pkg = bindir / 'pkg-config'
    pkg.write_text('#!/bin/sh\nexec ' + shlex.quote(shutil.which('pkg-config')) + ' --static "$@"\n')
    pkg.chmod(0o755)
    env = os.environ.copy()
    for key in ['CPATH', 'C_INCLUDE_PATH', 'CPLUS_INCLUDE_PATH', 'LIBRARY_PATH',
                'SDKROOT', 'MACOSX_DEPLOYMENT_TARGET', 'IPHONEOS_DEPLOYMENT_TARGET']:
        env.pop(key, None)
    prefix = base / 'sysroot'
    env.update(CC=str(bindir / 'clang'), CXX=str(bindir / 'clang++'),
        AR='/usr/bin/ar', RANLIB='/usr/bin/ranlib', STRIP='/usr/bin/strip',
        CFLAGS='-O2 -std=gnu99 -fno-common -Werror=unguarded-availability',
        CXXFLAGS='-O2 -fno-common -Werror=unguarded-availability',
        CPPFLAGS=f'-I{prefix}/include -I{PORT} -DCONFIG_AIRFLOAT_IOS6=1',
        LDFLAGS=f'-Wl,-ld_classic -L{prefix}/lib -L{theos}/vendor/lib',
        LIBS='-lgcc_s.1',
        PKG_CONFIG=str(pkg), PKG_CONFIG_PATH='', PKG_CONFIG_LIBDIR=str(prefix / 'lib/pkgconfig'),
        PKG_CONFIG_SYSROOT_DIR='',
        ac_cv_func_clock_gettime='no', ac_cv_func_getentropy='no',
        ac_cv_func_getrandom='no', ac_cv_func_aligned_alloc='no',
        ac_cv_func_memset_s='no', ac_cv_func_explicit_bzero='no',
        ac_cv_func_explicit_memset='no', ac_cv_func_memset_explicit='no',
        PATH='/opt/homebrew/opt/libtool/libexec/gnubin:/opt/homebrew/bin:' + env['PATH'])
    return env, sdk


def build(name, base, env, sdk, log, jobs):
    src = prepare(name, base, env, log)
    prefix = base / 'sysroot'; prefix.mkdir(exist_ok=True)
    common = [f'--host=arm-apple-darwin', f'--prefix={prefix}', '--disable-shared', '--enable-static']
    if name == 'mbedtls':
        dest = src / 'cmake-build'
        run(['cmake', '-S', src, '-B', dest, '-G', 'Ninja', '-DCMAKE_SYSTEM_NAME=iOS',
             '-DCMAKE_OSX_ARCHITECTURES=armv7', '-DCMAKE_OSX_DEPLOYMENT_TARGET=6.0',
             f'-DCMAKE_OSX_SYSROOT={sdk}', f'-DCMAKE_C_COMPILER={env["CC"]}',
             f'-DCMAKE_C_FLAGS=-O2 -Werror=unguarded-availability -I{PORT} -DCONFIG_AIRFLOAT_IOS6=1',
             '-DCMAKE_TRY_COMPILE_TARGET_TYPE=STATIC_LIBRARY',
             '-DENABLE_PROGRAMS=OFF', '-DENABLE_TESTING=OFF', '-DUSE_SHARED_MBEDTLS_LIBRARY=OFF',
             f'-DCMAKE_INSTALL_PREFIX={prefix}'], src, env, log)
        run(['cmake', '--build', dest, '-j', jobs], src, env, log)
        run(['cmake', '--install', dest], src, env, log)
        return
    if name == 'ffmpeg':
        # PCM S16BE is also used for uncompressed AirPlay packets.
        run(['./configure', f'--prefix={prefix}', '--enable-cross-compile', '--target-os=darwin',
             '--arch=arm', '--cpu=armv7-a', f'--cc={env["CC"]}', f'--sysroot={sdk}',
             '--disable-shared', '--enable-static', '--enable-pic', '--disable-programs', '--disable-doc',
             '--disable-autodetect', '--disable-everything', '--disable-avdevice',
             '--disable-avfilter', '--disable-swscale', '--disable-network',
             '--enable-decoder=aac,alac,pcm_s16be', '--enable-parser=aac',
             '--enable-demuxer=aac,mov', '--enable-protocol=file', '--enable-swresample',
             '--extra-cflags=-miphoneos-version-min=6.0 -Werror=unguarded-availability',
             '--extra-ldflags=-miphoneos-version-min=6.0 -Wl,-ld_classic'], src, env, log)
    else:
        if not (src / 'configure').exists():
            run(['autoreconf', '-fi'], src, env, log)
        options = {
            'nqptp': [],
            'popt': ['--disable-nls'],
            'libconfig': ['--disable-cxx', '--disable-examples'],
            'libplist': ['--without-cython', '--without-tools', '--without-tests'],
            'libsodium': ['--disable-ssp', '--disable-asm'],
            'libgpg-error': ['--disable-nls', '--disable-doc', '--disable-tests',
                             '--disable-languages', '--disable-dependency-tracking'],
            'libgcrypt': ['--with-libgpg-error-prefix=' + str(prefix), '--disable-doc',
                          '--disable-asm', '--disable-jent-support', '--disable-padlock-support'],
            'shairport-sync': ['--with-os=darwin', '--with-airplay-2', '--with-ssl=mbedtls',
                '--with-dns_sd', '--with-coreaudio', '--with-dummy', '--with-metadata', '--with-ffmpeg',
                '--without-soxr', '--without-libdaemon', '--sysconfdir=/var/mobile/Library/AirFloat'],
        }[name]
        # Static mbedTLS dependency order is significant to configure link probes.
        if name == 'shairport-sync':
            env = dict(env, LIBS='-lmbedtls -lmbedx509 -lmbedcrypto -lm -lz -lgcc_s.1')
        run(['./configure', *common, *options], src, env, log)
    if name == 'libplist':
        # Upstream always builds its optional C++ wrapper in `make all`.
        # Build/install the C library consumed by Shairport, without adding libc++.
        run(['make', '-C', 'libcnary', '-j', jobs], src, env, log)
        run(['make', '-C', 'src', '-j', jobs, 'libplist-2.0.la'], src, env, log)
        run(['make', '-C', 'src', 'install-libLTLIBRARIES',
             'lib_LTLIBRARIES=libplist-2.0.la', 'install-pkgconfigDATA',
             'pkgconfig_DATA=libplist-2.0.pc'], src, env, log)
        run(['make', '-C', 'include', 'install'], src, env, log)
        return
    make = ['make', '-C', 'lib'] if name == 'libconfig' else ['make']
    if name == 'libgcrypt':
        # The upstream test suite itself hard-codes __thread. Target smoke tests
        # exercise the pthread TLS port; don't build unused upstream test executables.
        make += ['SUBDIRS=compat mpi cipher random src']
    if name == 'shairport-sync':
        # Automake chooses CXXLD because another optional backend has C++ sources.
        # This configuration contains only C; keep libc++ out of the runtime.
        make += ['CXXLINK=$(LINK)']
    run([*make, '-j', jobs], src, env, log)
    if name in ['nqptp', 'shairport-sync']:
        dest = base / 'bin'; dest.mkdir(exist_ok=True)
        shutil.copy2(src / name, dest / name)
        run(['ldid', '-S', dest / name], src, env, log)
    else:
        run([*make, 'install'], src, env, log)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('components', nargs='*', choices=ORDER)
    parser.add_argument('--build-dir', type=Path, default=ROOT / 'build/stage-b')
    parser.add_argument('-j', '--jobs', type=int, default=4)
    args = parser.parse_args()
    base = args.build_dir.resolve(); base.mkdir(parents=True, exist_ok=True)
    env, sdk = environment(base)
    logs = base / 'logs'; logs.mkdir(exist_ok=True)
    (base / 'receipts').mkdir(exist_ok=True)
    (base / 'build-environment.json').write_text(json.dumps({
        'sdk': str(sdk), 'target': 'armv7-apple-ios6.0',
        'environment': {k: env[k] for k in ['CC', 'CFLAGS', 'CPPFLAGS', 'LDFLAGS', 'PKG_CONFIG_LIBDIR']},
        'compiler': subprocess.check_output([env['CC'], '--version'], text=True),
        'tools': {tool: subprocess.check_output([tool, '--version'], text=True, env=env).splitlines()[0]
                  for tool in ['autoconf', 'automake', 'pkg-config', 'cmake', 'ninja']},
        'sdk_libSystem_stub_sha256': sha(sdk / 'usr/lib/libSystem.tbd'),
        'theos_libgcc_stub_sha256': sha(Path(os.environ.get('THEOS', '/Volumes/Optane/theos')) /
                                       'vendor/lib/libgcc_s.1.tbd'),
        'sources': LOCK}, indent=2) + '\n')
    for name in args.components or ORDER:
        print('Building ' + name, flush=True)
        (base / 'receipts' / (name + '.json')).unlink(missing_ok=True)
        path = logs / (name + '.log')
        try:
            with path.open('w') as log:
                build(name, base, env, sdk, log, str(args.jobs))
            receipt(name, base, env, sdk)
        except subprocess.CalledProcessError:
            print('\n'.join(path.read_text().splitlines()[-45:]), flush=True)
            raise SystemExit(f'FAILED {name}; see {path}')
        print('Built ' + name, flush=True)


if __name__ == '__main__':
    main()
