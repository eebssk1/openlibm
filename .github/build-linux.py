"""Build one native Linux nightly. No consumer or numerical tests here."""

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from datetime import date
from pathlib import Path

LINKS = {'lib/libm.a': 'libopenlibm.a', 'lib64/libm.so': 'libm.so.6'}
AIREGEVT = ['-mllvm', '--regalloc-enable-advisor=release', '-mllvm', '--enable-local-reassign=true']


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def output(*args):
    return subprocess.check_output(args, text=True)


def tuning(cpu):
    # Use the patched driver's default ISA on both axes.
    return ['-mtune=broadwell'] if cpu == 'x86_64' else []


def compile_flags(args, asm=False):
    # Validate the ordered pairs before set-based checks. No other backend
    # arguments (including joined forms or stray operands) are expected.
    if not asm:
        require('-mllvm' in args, args)
        start = args.index('-mllvm')
        end = start + len(AIREGEVT)
        require(args[start:end] == AIREGEVT, args)
        args = args[:start] + args[end:]
    require(not any(a.startswith(('-mllvm', '--', '-Xclang', '@')) for a in args), args)
    return set(args)


def check_build(build, cc, cpu):
    strict = {'-std=c99', '-fno-builtin', '-fno-fast-math', '-frounding-math', '-fmath-errno',
              '-ffp-contract=off', '-ffp-exception-behavior=strict', '-fno-lto',
              '-ffunction-sections', '-fdata-sections'}
    common = {*tuning(cpu), '-fPIC', '-DOPENLIBM_FIX_NEXT_FAMILY', '-DOPENLIBM_STATIC_LIB',
              '-DOPENLIBM_USE_HOST_FENV_H'}
    members = []
    for entry in json.loads((build / 'compile_commands.json').read_text()):
        line = entry['command']
        args = shlex.split(line)
        source = Path(entry['file'])
        asm = source.suffix == '.S'
        require(asm or source.suffix == '.c', line)
        flags = compile_flags(args, asm)
        require(Path(args[0]).samefile(cc) and common <= flags and source.stem != 'fenv', line)
        require(('-DASSEMBLER' in flags and not strict & flags) if asm else strict <= flags, line)
        allowed = common.copy()
        if not asm:
            allowed |= strict | {'-O3', '-fno-strict-aliasing'}
        require(all(f in allowed for f in flags if f.startswith(('-m', '-O', '-f'))), line)
        members.append(source.name + '.o')

    nasm = sum(m.endswith('.S.o') for m in members)
    require(members and (nasm > 0) == (cpu == 'x86_64'), 'Unexpected C/ASM selection')
    deps = output('ninja', '-C', build, '-t', 'deps').splitlines()
    objects = {Path(s.partition(':')[0]).name for s in deps if s and not s[0].isspace()}
    require(objects == set(members) and not any('(STALE)' in s for s in deps),
            'Missing or stale object dependencies')
    files = {(build / s.strip()).resolve() for s in deps if s and s[0].isspace()}
    require(not any(p.name.startswith('openlibm_fenv_') for p in files), 'Private fenv header')
    # Check actual includes against the native glibc package, not a guessed multiarch layout.
    native = output('dpkg', '--print-architecture').strip()
    headers = output('dpkg-query', '-L', f'libc6-dev:{native}').splitlines()
    expected = {Path(p).resolve() for p in headers if p.endswith('/fenv.h')}
    bits = {p for p in expected if p.parent.name == 'bits'}
    require(bits and expected - bits and {p for p in files if p.name == 'fenv.h'} == expected,
            'Wrong fenv headers')
    print(f'{cpu}: {len(members) - nasm} C, {nasm} ASM')
    return members, files


def check_archive(archive, members, machine):
    actual = output('ar', 't', archive).splitlines()
    require(sorted(actual) == sorted(members) and len(set(actual)) == len(actual), 'Wrong members')
    # ELF64, little-endian, ET_REL, e_machine. Reject bitcode and mixed architectures.
    with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
        subprocess.run(['ar', 'x', archive.resolve()], cwd=tmp, check=True)
        for member in actual:
            with (Path(tmp) / member).open('rb') as obj:
                header = obj.read(20)
            require(header.startswith(b'\x7fELF\x02\x01') and header[16:18] == b'\x01\x00' and
                    header[18:20] == machine.to_bytes(2, 'little'), f'Wrong ELF object: {member}')
        # With function sections, unrelated functions can both have offset zero.
        symbols = output('readelf', '-Ws', Path(tmp) / 's_nextafterl.c.o')
        aliases = {}
        for line in symbols.splitlines():
            fields = line.split()
            if fields and fields[-1] in ('nextafterl', 'nexttowardl'):
                aliases[fields[-1]] = (fields[-2], fields[1])  # section, value
        require(len(aliases) == 2 and aliases['nextafterl'] == aliases['nexttowardl'],
                'Incorrect long double alias')

    names = 'nextafter nextafterf nextafterl nexttoward nexttowardf nexttowardl nearbyint rint fma'
    expected = {name: f's_{name}.c.o' for name in names.split()}
    expected['nexttowardl'] = expected['nextafterl']
    expected['pow'] = 'e_pow.c.o'
    host = {'feclearexcept', 'fegetenv', 'fegetexceptflag', 'fegetround', 'feholdexcept',
            'feraiseexcept', 'fesetenv', 'fesetexceptflag', 'fesetround', 'fetestexcept',
            'feupdateenv', 'feenableexcept', 'fedisableexcept', 'fegetexcept', 'fesetexcept',
            'fetestexceptflag', 'fegetmode', 'fesetmode'}
    found = set()
    imports = set()
    for line in output('nm', '-A', '-P', archive).splitlines():
        location, _, info = line.rpartition(']:')
        member = location.rsplit('[', 1)[-1]
        symbol, kind, *_ = info.split()
        name = symbol.split('@')[0]
        # Include local, weak and private aliases; only host API imports are allowed.
        if re.search(r'(^|_)fe(nv|_dfl|_nomask|get|set|hold|update|clear|raise|test|enable|disable)', name):
            require(kind == 'U' and name in host, line)
            if member == expected['nearbyint']:
                imports.add(name)
        if name in expected and kind != 'U':
            require(name not in found and member == expected[name] and kind == 'T', line)
            found.add(name)
    require(found == expected.keys(), 'Missing math entry')
    require({'fegetenv', 'fesetenv'} <= imports, 'Missing host environment imports')


def glibc_sources(directory, version):
    # APT authenticates the source files against the signed Debian Sources index.
    directory.mkdir()
    subprocess.run(['apt-get', 'source', '--only-source', '--download-only', 'glibc=' + version],
                   cwd=directory, check=True)
    upstream = 'glibc-' + version.rsplit('-', 1)[0]
    dsc = directory / f'glibc_{version}.dsc'
    original = directory / (upstream.replace('-', '_') + '.orig.tar.xz')
    debian = directory / f'glibc_{version}.debian.tar.xz'
    require({'Source: glibc', 'Version: ' + version} <= set(dsc.read_text().splitlines()), 'Wrong glibc source')
    lesser, copyright = directory / 'COPYING.LIB', directory / 'copyright'
    with tarfile.open(original) as tar:
        require(tar.getmember(upstream + '/configure').isfile(), 'Missing glibc build system')
        lesser.write_bytes(tar.extractfile(upstream + '/COPYING.LIB').read())
    with tarfile.open(debian) as tar:
        for name in ('rules', 'rules.d/build.mk', 'control', 'patches/series'):
            require(tar.getmember('debian/' + name).isfile(), 'Missing Debian build inputs')
        copyright.write_bytes(tar.extractfile('debian/copyright').read())
    require(b'Version 2.1' in lesser.read_bytes(), 'Expected LGPL 2.1')
    return {dsc, original, debian, lesser, copyright}


def openlibm_sources(directory, files, build):
    # Only the actual kernel inputs and the files needed to configure/rebuild this axis.
    paths = {Path(name) for name in ('CMakeLists.txt', 'Make.inc', 'LICENSE.md', 'LINUX-RELEASE.md',
             'cmake/LinuxHostFenv.cmake', 'cmake/openlibm-host.pc.in', '.github/build-linux.py',
             '.github/build-hybrid.py', '.github/hybrid-compat.c', '.github/workflows/mybuild.yml',
             'include/openlibm.h', 'include/openlibm_defs.h', 'include/openlibm_math.h',
             'include/openlibm_complex.h', 'include/openlibm_fenv.h')}
    for source in files:
        if source.is_relative_to(Path.cwd()) and not source.is_relative_to(build):
            path = source.relative_to(Path.cwd())
            require(path.parts[0] in {'amd64', 'aarch64', 'i387', 'bsdsrc', 'src', 'ld80', 'ld128', 'include'}
                    and path.suffix in {'.c', '.h', '.S'}, f'Unexpected project dependency: {path}')
            paths.add(path)
    for path in paths:
        require(path.resolve() == Path.cwd() / path and path.is_file(), f'Invalid source: {path}')
        (directory / path.parent).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, directory / path)
    return {directory / path for path in paths}


def add_hybrid(arch, cc, work, prefix, archive, files):
    out = work / 'hybrid'
    original = archive.read_bytes()
    subprocess.run([sys.executable, '-B', '.github/build-hybrid.py', arch, cc, archive, out], check=True)
    require(archive.read_bytes() == original, 'Hybrid build changed the static archive')
    payload = set()
    for name in ('openlibm_all.o', 'libopenlibm.syms', 'libopenlibm.map'):
        payload.add((out / name).rename(prefix / 'lib' / name))
    # A sibling libm.so.6 would capture the script's system fallback.
    (prefix / 'lib64').mkdir()
    payload.add((out / 'libm.so.6').rename(prefix / 'lib64/libm.so.6'))
    script = prefix / 'lib/libm.so'
    script.write_text('INPUT ( openlibm_all.o AS_NEEDED ( libm.so.6 ) )\n')
    payload.add(script)
    for name, target in LINKS.items():
        (prefix / name).symlink_to(target)
    hybrid = out.rename(prefix / 'hybrid')
    relink = hybrid / 'relink'
    record = json.loads((relink / 'build.json').read_text())
    compile_flags(record['compile'])
    require(not any(a.startswith('-mllvm') or a in AIREGEVT for a in record['link']), 'Backend flags on link')
    payload.update(relink / name for name in ('abi.tsv', 'members.tsv', 'build.json', 'hybrid-compat.c',
                                              'legacy.h', 'public.map'))
    payload.update(relink / arg for arg in record['link'] if arg.startswith('fenv/'))
    recipe = relink / 'relink.sh'
    commands = [*record['prepare'], record['compile'], record['link']]
    recipe.write_text('#!/bin/sh\nset -eu\n' + ''.join(shlex.join(cmd) + '\n' for cmd in commands))
    payload.add(recipe)
    packages = record['packages']
    version, = [p['source_version'] for name, p in packages.items() if name.startswith('libc6-dev:')]
    payload |= glibc_sources(hybrid / 'glibc', version)
    payload |= openlibm_sources(hybrid / 'openlibm', files, work / 'build')
    gcc, = [p.split(':')[0] for p in packages if p.startswith('libgcc-')]
    shutil.copyfile(Path('/usr/share/doc') / gcc / 'copyright', hybrid / 'libgcc-copyright')
    require('GCC RUNTIME LIBRARY EXCEPTION' in (hybrid / 'libgcc-copyright').read_text(), 'Missing GCC exception')
    shutil.copyfile('/usr/share/common-licenses/GPL-3', hybrid / 'GPL-3')
    (hybrid / 'REBUILD.txt').write_text(f'''Hybrid libm.so.6 — combined on {date.today()} (Debian glibc {version})

This combined library is distributed under LGPL-2.1-or-later. See glibc/COPYING.LIB
and glibc/copyright; keep the original OpenLibm licenses and NOTICES as well.
The uncombined glibc fenv objects are in relink/fenv (see relink/members.tsv).
No glibc sources were edited here. We combined those objects with the corrected
OpenLibm next-family kernels, replacing signgam in the link copy only, adding
gamma compatibility code and exporting selected GLIBC versions. Only x86-64
needs a nearbyintl wrapper; AArch64 uses the kernel from the archive.
See relink/build.json for packages, tools, commands and libgcc members; see
libgcc-copyright for the GCC Runtime Library Exception and GPL-3 for its base
license. Modification, relinking, compatible replacement and reverse engineering
to debug your modifications are permitted. No warranty.

From this directory, with matching native Debian development packages, GNU
binutils and the recorded clang on PATH, use a new writable directory:

    mkdir rebuild
    cp -R relink rebuild/
    cp ../lib/libopenlibm.a rebuild/relink/
    (cd rebuild/relink && sh relink.sh)

Edit the copied inputs before the last step as desired. The output corresponds
to ../lib64/libm.so.6, NOT ../lib/libm.so (a linker script). Test rebuild/libm.so.6
with the loader's --library-path set to the absolute rebuild directory. Keep it
out of ../lib so the script can find the system libm.so.6.
To replace fenv objects, unpack with dpkg-source -x glibc/*.dsc, edit and run
dpkg-buildpackage -b -uc -us in the source tree with its build dependencies.
Extract libc6-dev with dpkg-deb -x and use ar x on the real glibc_archive named
in build.json to replace the members in rebuild/relink/fenv before relinking.

openlibm/ contains the corresponding native source subset and build scripts.
For a full package rebuild there, enable matching signed Debian deb-src indexes
and use the dependencies and compiler in .github/workflows/mybuild.yml:
    python3 -B .github/build-linux.py {arch} "$(command -v clang)"
''')
    return payload | {hybrid / name for name in ('REBUILD.txt', 'libgcc-copyright', 'GPL-3')}


def pack(arch, prefix, payload):
    # Only the two fixed sibling aliases may be links. Both targets must also
    # pass the regular-file checks and byte comparison below.
    links = {prefix / name: target for name, target in LINKS.items()}
    require(not links.keys() & payload and prefix / 'lib/libm.so.6' not in payload, 'Invalid library layout')
    for path, target in links.items():
        require(path.is_symlink() and os.readlink(path) == target and path.with_name(target) in payload,
                f'Invalid release link: {path}')
    for path in payload:
        require(path.is_relative_to(prefix) and path.resolve() == path and path.is_file() and
                path.stat().st_nlink == 1 and path.stat().st_size, f'Invalid payload: {path}')
    paths = payload | links.keys()
    dirs = {p for path in paths for p in path.parents if p != prefix and p.is_relative_to(prefix)}
    require(set(prefix.rglob('*')) == paths | dirs, 'Unexpected release files')
    entries = {str(path.relative_to(prefix.parent)): path for path in paths}
    target = Path(f'openlibm-build-{arch}.tb2')
    tmp = prefix.parent / target
    with tarfile.open(tmp, 'w:bz2') as tar:
        for name, path in sorted(entries.items()):
            info = tar.gettarinfo(str(path), name)
            info.uid = info.gid = 0
            info.uname = info.gname = ''
            if path in links:
                tar.addfile(info)
            else:
                with path.open('rb') as stream:
                    tar.addfile(info, stream)
    with tarfile.open(tmp, 'r|bz2') as tar:
        for item in tar:
            require(item.name in entries, f'Unexpected or duplicate entry: {item.name}')
            path = entries.pop(item.name)
            if path in links:
                require(item.issym() and item.linkname == links[path] and item.size == 0, item.name)
            else:
                require(item.type == tarfile.REGTYPE and not item.linkname and
                        tar.extractfile(item).read() == path.read_bytes(), item.name)
    require(not entries, 'Incomplete release archive')
    tmp.replace(target)
    print(f'{target}: {target.stat().st_size} bytes')


def build_package(arch, cc, work):
    cpu, machine = {
        'x86': ('x86_64', 62),  # EM_X86_64
        'arm': ('aarch64', 183),  # EM_AARCH64
    }[arch]
    require(os.uname().machine == cpu, 'Native runner required')
    print(output(cc, '--version'), flush=True)
    macros = output(cc, '-dM', '-E', '-x', 'c', os.devnull).split()
    require({'__clang__', '__linux__', f'__{cpu}__'} <= set(macros), 'Expected native Linux Clang')
    build, prefix = work / 'build', work / 'openlibm-build'
    subprocess.run(['cmake', '-S', '.', '-B', build, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release',
                    '-DBUILD_SHARED_LIBS=OFF', '-DOPENLIBM_LINUX_HOST_FENV=ON',
                    '-DOPENLIBM_NIGHTLY_AIREGEVT=ON',
                    f'-DCMAKE_C_COMPILER={cc}', f'-DCMAKE_ASM_COMPILER={cc}',
                    '-DCMAKE_C_FLAGS=' + ' '.join([*tuning(cpu), '-ffunction-sections', '-fdata-sections']),
                    '-DCMAKE_ASM_FLAGS=' + ' '.join(tuning(cpu)), '-DCMAKE_ASM_FLAGS_RELEASE=',
                    '-DCMAKE_EXPORT_COMPILE_COMMANDS=ON',
                    '-DCMAKE_INSTALL_LIBDIR=lib', f'-DCMAKE_INSTALL_PREFIX={prefix}'], check=True)
    subprocess.run(['cmake', '--build', build, '--target', 'openlibm', '--verbose'], check=True)
    members, files = check_build(build, cc, cpu)
    subprocess.run(['cmake', '--install', build], check=True)
    archive = prefix / 'lib/libopenlibm.a'
    pc = prefix / 'lib/pkgconfig/openlibm-host.pc'
    require({p for p in prefix.rglob('*') if p.is_symlink() or not p.is_dir()} == {archive, pc}
            and not any(p.is_symlink() for p in (archive, pc)), 'Unexpected installation or alias')
    check_archive(archive, members, machine)
    metadata = pc.read_text()
    require('libdir=${pcfiledir}/..' in metadata.splitlines() and str(work) not in metadata and
            [s for s in metadata.splitlines() if s.startswith('Libs')] == ['Libs: ${libdir}/libopenlibm.a -lm'],
            'Invalid pkg-config file')

    # Preserve the project license and individual notices from compiled sources and headers.
    notices = set()
    for path in files:
        if path.is_relative_to(Path.cwd()):
            for block in re.findall(rb'/\*.*?\*/', path.read_bytes(), re.DOTALL):
                if re.search(rb'copyright|public domain|permission to|redistribution', block, re.IGNORECASE):
                    notices.add(block)
    require(notices, 'No source notices found')
    (prefix / 'LICENSE.md').write_bytes(Path('LICENSE.md').read_bytes())
    (prefix / 'NOTICES').write_bytes(b'\n\n'.join(sorted(notices)) + b'\n')
    shutil.copyfile('LINUX-RELEASE.md', prefix / 'LINUX-RELEASE.md')
    payload = {archive, pc, prefix / 'LICENSE.md', prefix / 'NOTICES', prefix / 'LINUX-RELEASE.md'}
    payload |= add_hybrid(arch, cc, work, prefix, archive, files)
    pack(arch, prefix, payload)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(dir=Path.cwd()) as directory:
        build_package(sys.argv[1], sys.argv[2], Path(directory))
