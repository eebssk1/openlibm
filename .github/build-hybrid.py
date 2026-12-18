"""Native Debian companion to build-linux.py, after check_archive().

From the repository root: python3 .github/build-hybrid.py x86|arm CLANG ARCHIVE NEW_DIR
Keep relink/ (including extracted glibc objects) with the DSO, not the static library.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple


def require(ok, message):
    if not ok:
        raise SystemExit(message)


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True, env={**os.environ, 'LC_ALL': 'C'})


class Symbol(NamedTuple):
    value: str
    size: str
    kind: str
    bind: str
    visibility: str
    section: str
    name: str


def symbols(path, dynamic=False):
    member = ''
    for line in run('readelf', '-W', '--dyn-syms' if dynamic else '-s', path).splitlines():
        if line.startswith('File: '):
            member = line.rpartition('(')[2].removesuffix(')')
        fields = line.split()
        if len(fields) >= 8 and fields[0].rstrip(':').isdigit():
            yield member, Symbol(*fields[1:8])


def public(s):
    return s.section.isdigit() and s.visibility == 'DEFAULT' and s.bind in ('GLOBAL', 'WEAK')


def dynamic(path):
    exports, imports = {}, {}
    for _, s in symbols(path, True):
        if s.section == 'UND':
            imports[s.name] = s.bind
        elif s.kind == 'SECTION' and s.bind == 'LOCAL' and s.section.isdigit():
            continue  # AArch64 BFD includes local section markers in .dynsym.
        elif s.section == 'ABS' and re.fullmatch(r'GLIBC_[0-9.]+', s.name):
            continue  # version node
        else:
            require(public(s) and s.name not in exports, f'Unexpected dynamic symbol: {s}')
            exports[s.name] = s
    return exports, imports


def math_api(archive, work, out):
    # A partial link resolves aliases and internal references without mutating the archive.
    obj = work / 'math.o'
    run('ld.bfd', '-r', '--whole-archive', archive, '--no-whole-archive', '-o', obj)
    entries = [s for _, s in symbols(obj)]
    defined = {s.name: s for s in entries if public(s) and s.kind == 'FUNC'}
    # Public math & complex prototypes, including (isinf)/(isnan), not macros,
    # private classifiers, objects, or the non-math isopenlibm identification hook.
    headers = '\n'.join(Path(f'include/openlibm_{h}.h').read_text() for h in ('math', 'complex'))
    prototypes = set(re.findall(
        r'^(?:OLM_DLLEXPORT\s+)?(?:long\s+)?(?:int|long|float|double|void)(?:\s+complex)?'
        r'\s+\(?([a-z][a-z0-9_]*)\)?\s*\(', re.sub(r'/\*.*?\*/', '', headers, flags=re.DOTALL), re.MULTILINE))
    names = (prototypes & defined.keys()) - {'isopenlibm'}
    required = {'nextafter', 'nextafterf', 'nextafterl', 'nexttoward', 'nexttowardf', 'nexttowardl',
                'nearbyint', 'pow', 'sqrt', 'rintl', 'lgamma_r', 'lgammaf_r', 'lgammal_r', 'cexp',
                'cpowf', 'csqrtl', 'isnan', 'isnanf', 'isinf', 'isinff'}
    require(required <= names, f'Missing math API: {required - names}')
    for s in entries:
        if s.section != 'UND' and re.match(r'^_*fe(?:nv|_|get|set|hold|update|clear|raise|test|enable|disable)', s.name):
            raise SystemExit(f'Environment definition in math archive: {s}')
    imports = {s.name for s in entries if s.section == 'UND'}
    require({'signgam', 'fegetenv', 'fesetenv'} <= imports, 'Missing host data or fenv references')
    # objcopy takes bare names, not the braced dynamic-list syntax.
    keep = work / 'math.names'
    keep.write_text(''.join(n + '\n' for n in sorted(names)))
    merged = out / 'openlibm_all.o'
    run('objcopy', f'--keep-global-symbols={keep}', obj, merged)
    final = [s for _, s in symbols(merged)]
    require({s.name for s in final if s.section == 'UND'} == imports, 'Changed math imports')
    exported = [s for s in final if s.section != 'UND' and s.bind != 'LOCAL']
    require({s.name for s in exported} == names and all(public(s) and s.kind == 'FUNC' for s in exported),
            'Wrong merged math exports')
    functions = {s.name: s for s in final if s.kind == 'FUNC'}
    for alias, base in [('nexttowardl', 'nextafterl'), ('isinff', '__isinff'), ('isnanf', '__isnanf')]:
        a, b = functions[alias], functions[base]
        require((a.section, a.value) == (b.section, b.value), f'Wrong alias: {alias}')
    body = ''.join(f'  {n};\n' for n in sorted(names))
    (out / 'libopenlibm.syms').write_text('{\n' + body + '};\n')
    (out / 'libopenlibm.map').write_text('{ global:\n' + body + 'local: *;\n};\n')
    return names, imports


def native_inputs(cc, deb, record):
    def locate(name, package):
        path = Path(run(*cc, '--rtlib=libgcc', '-print-file-name=' + name).strip()).resolve(strict=True)
        owner = run('dpkg-query', '-S', path).split(': ', 1)[0]
        require(re.fullmatch(package, owner), f'Unexpected {name} provider: {owner}')
        return path, owner

    system, runtime = locate('libm.so.6', 'libc6:' + deb)
    archive, dev = locate('libm.a', 'libc6-dev:' + deb)
    _, gcc = locate('libgcc.a', r'libgcc-\d+-dev:' + deb)
    packages = {}
    for pkg in (runtime, dev, gcc, 'binutils'):
        binary, source, version = run('dpkg-query', '-W', '-f=${Version} ${source:Package} ${source:Version}', pkg).split()
        packages[pkg] = {'binary_version': binary, 'source': source, 'source_version': version}
    require(packages[runtime] == packages[dev] and packages[dev]['source'] == 'glibc',
            'Mismatched glibc development and runtime packages')
    record['packages'] = packages
    with archive.open('rb') as f:
        if f.read(8) != b'!<arch>\n':
            # Parse only the native Debian GROUP, never pass the script or libmvec to ld.
            matches = re.findall(r'\bGROUP\s*\(\s*(/[^\s()]+/libm-[0-9.]+\.a)(?=\s|\))', archive.read_text())
            require(len(matches) == 1, 'Unsupported libm.a script')
            archive = Path(matches[0]).resolve(strict=True)
            require(run('dpkg-query', '-S', archive).startswith(dev + ': '), 'Wrong static libm owner')
            with archive.open('rb') as ar:
                require(ar.read(8) == b'!<arch>\n', 'Expected regular native ar archive')
    record['glibc_archive'] = archive.name
    return system, archive


def extract_fenv(cc, archive, defaults, work, relink, arch):
    header = run(*cc, '-D_GNU_SOURCE', '-E', '-P', '-x', 'c', '-include', 'fenv.h', os.devnull)
    api = set(re.findall(r'^extern int (fe[a-z]+)\s*\(', header, re.MULTILINE))
    require(len(api) == 18 and api == {n for n in defaults if re.fullmatch('fe[a-z]+', n)},
            f'Unexpected native fenv API: {sorted(api)}')
    members = run('ar', 't', archive).splitlines()
    require(len(members) == len(set(members)), 'Ambiguous glibc archive members')
    chosen = {}
    for member, s in symbols(archive):
        if s.name in api and s.bind != 'LOCAL' and s.section != 'UND':
            require(public(s) and s.kind == 'FUNC' and s.name not in chosen and
                    re.fullmatch(r'[A-Za-z0-9_][A-Za-z0-9_.-]*\.o', member), f'Bad fenv provider: {member} {s}')
            chosen[s.name] = (member, s.bind)
    require(chosen.keys() == api, f'Missing fenv providers: {api - chosen.keys()}')
    objects = sorted({m for m, _ in chosen.values()})
    directory = relink / 'fenv'
    directory.mkdir()
    run('ar', 'x', archive, *objects, cwd=directory)
    paths = ['fenv/' + m for m in objects]
    # Resolve private aliases between selected members; don't silently pull
    # foreign math or architecture-specific helpers from the rest of libm.a.
    obj = work / 'env.o'
    run('ld.bfd', '-r', *paths, '-o', obj, cwd=relink)
    allowed = {'__stack_chk_fail', 'memcpy', 'memset'}
    if arch == 'arm':
        allowed.add('__stack_chk_guard')  # loader data, not an x86 TLS canary
    for _, s in symbols(obj):
        if s.section == 'UND':
            require(s.name in allowed, f'Unclosed fenv dependency: {s}')
        elif s.bind != 'LOCAL':
            require(s.kind == 'FUNC' and s.name.removeprefix('__') in api, f'Extra glibc definition: {s}')
    with (relink / 'members.tsv').open('w') as table:
        print('entry\tmember\tbinding\tdefault', file=table)
        for n in sorted(api):
            print(n, *chosen[n], defaults[n], sep='\t', file=table)
    return api, paths


def version_files(system, defaults, math, env, relink, arch):
    # Only implemented public interfaces with matching ABI. In particular,
    # never infer __*_finite or *f128 interfaces from long double precision.
    extra = {'signgam', '__signgam', 'gamma', 'gammaf', 'gammal', 'nearbyintl'}
    # AArch64 uses s_rintl.c, which already defines nearbyintl alongside rintl.
    overlap = {'nearbyintl'} if arch == 'arm' else set()
    require((math & (extra | env)) == overlap and extra <= defaults.keys(), 'Incompatible DSO additions')
    # The OpenLibm ilogb sentinels do not implement glibc's contract.
    names = ((math & defaults.keys()) - {'ilogb', 'ilogbf', 'ilogbl'}) | env | extra
    target = {n for n in system if n.partition('@')[0] in names}
    groups: dict[str, list[str]] = {}
    legacy = []
    for symbol in sorted(target):
        match = re.fullmatch(r'(__signgam|[a-z][a-z0-9_]*)(@@?)(GLIBC_[0-9.]+)', symbol)
        if not match:
            raise SystemExit(f'Unknown version: {symbol}')
        name, marker, version = match.groups()
        if marker == '@@':
            groups.setdefault(version, []).append(name)
            continue
        # Reject newly versioned functions until their historical signatures are reviewed.
        stem = name.rstrip('fl')
        require(stem in {'exp', 'exp2', 'log', 'log2', 'lgamma', 'pow', 'hypot', 'fmod'} and
                version == defaults['gamma'], f'Unreviewed old ABI: {symbol}')
        arity = 2 if stem in {'pow', 'hypot', 'fmod'} else 1
        kind = {'': 'double', 'f': 'float', 'l': 'long double'}[name[len(stem):]]
        callee = name[1:] if stem == 'lgamma' else name
        legacy.append(f'OLD{arity}({kind}, {name}, {callee}, "{version}")\n')
    (relink / 'legacy.h').write_text(''.join(legacy))
    versions = sorted(groups, key=lambda v: tuple(map(int, v[6:].split('.'))))
    parent = ''
    with (relink / 'public.map').open('w') as script:
        for version in versions:
            # BFD can localize old .symver aliases if '*' is on the base node.
            hide = 'local: *;' if version == versions[-1] else ''
            print(version, '{ global:', '; '.join(groups[version]) + ';', hide, '}', parent + ';', file=script)
            parent = version
    return target


def audit(dso, target, system, relink, arch):
    machine = 62 if arch == 'x86' else 183
    with dso.open('rb') as file:
        header = file.read(20)
    require(header.startswith(b'\x7fELF\x02\x01') and header[16:18] == b'\x03\x00' and
            header[18:20] == machine.to_bytes(2, 'little'), 'Expected native ELF64 DSO')
    elf = run('readelf', '-WdlV', dso)
    actual, imports = dynamic(dso)
    guard = '__stack_chk_guard@GLIBC_2.17'
    needed = ['libc.so.6']
    loader_guard = arch == 'arm' and imports.get(guard) == 'GLOBAL'
    if loader_guard:
        needed.append('ld-linux-aarch64.so.1')
    require(sorted(re.findall(r'\(NEEDED\).*?\[(.*?)\]', elf)) == sorted(needed), 'Unexpected DSO dependencies')
    require(re.findall(r'\(SONAME\).*?\[(.*?)\]', elf) == ['libm.so.6'], 'Wrong SONAME')
    require(not re.search(r'TEXTREL|GLIBC_PRIVATE|RPATH|RUNPATH| RWE ', elf) and
            re.search(r'GNU_STACK .* RW ', elf) and 'GNU_RELRO' in elf and 'BIND_NOW' in elf,
            'Unsafe DSO metadata')
    require(actual.keys() == target, f'Wrong DSO versions: {actual.keys() ^ target}')
    for pair in [('nextafterl@@', 'nexttowardl@@'), ('signgam@@', '__signgam@@')]:
        for table in (actual, system) if pair[0] == 'signgam@@' else (actual,):
            aliases = [s.value for n, s in table.items() if n.startswith(pair)]
            require(len(aliases) == 2 and aliases[0] == aliases[1], f'Wrong alias: {pair}')
    for n, bind in imports.items():
        if loader_guard and n == guard:
            continue
        hook = bind == 'WEAK' and n in {'__gmon_start__', '_ITM_registerTMCloneTable', '_ITM_deregisterTMCloneTable'}
        require(hook or re.fullmatch(r'(?:__ctype_b_loc|__stack_chk_fail|__cxa_finalize|memset|memcpy)@GLIBC_[0-9.]+', n),
                f'Unexpected dynamic import: {n}')
    with (relink / 'abi.tsv').open('w') as table:
        print('symbol\tsystem\thybrid', file=table)
        for n, s in sorted(system.items()):
            a = actual.get(n)
            if a:
                require((a.kind == 'FUNC' and s.kind in ('FUNC', 'IFUNC')) or
                        (n.startswith(('signgam@@', '__signgam@@')) and a.kind == s.kind == 'OBJECT' and
                         a.bind == s.bind and a.size == s.size == '4'),
                        f'Wrong ABI kind: {n}')
            print(n, s.kind + '/' + s.bind, a.kind + '/' + a.bind if a else '-', sep='\t', file=table)
    return imports, needed


def build(arch, clang, archive, out, work):
    cpu, deb, base = {'x86': ('x86_64', 'amd64', 'GLIBC_2.2.5'),
                      'arm': ('aarch64', 'arm64', 'GLIBC_2.17')}[arch]
    require(os.uname().machine == cpu and run('dpkg', '--print-architecture').strip() == deb,
            'Native Debian runner required')
    cc = [clang] + (['-mtune=broadwell'] if arch == 'x86' else [])
    macros = run(*cc, '-dM', '-E', '-x', 'c', os.devnull).split()
    require({'__clang__', '__linux__', f'__{cpu}__'} <= set(macros), 'Expected native Linux Clang')
    relink = out / 'relink'
    relink.mkdir(parents=True)
    record = {'arch': arch, 'clang': run(*cc, '--version').splitlines()[0], 'bfd': run('ld.bfd', '-v').strip()}
    # Drop the data-only member from a disposable copy for both links. Localizing
    # signgam would split lgamma's state from the executable and its plugins.
    # The script uses system data; the DSO supplies sized aliases (not --defsym).
    data = 's_signgam.c.o'
    definitions = [s.name for m, s in symbols(archive) if m == data and s.section.isdigit() and s.bind != 'LOCAL']
    require(definitions == ['signgam'], f'Unexpected {data} contents: {definitions}')
    prepare = [['cp', 'libopenlibm.a', 'math.a'], ['ar', 'd', 'math.a', data]]
    shutil.copyfile(archive, relink / 'math.a')
    run(*prepare[1], cwd=relink)
    math, imports = math_api(relink / 'math.a', work, out)
    system_file, native = native_inputs(cc, deb, record)
    system, _ = dynamic(system_file)
    defaults = dict(n.split('@@') for n in system if '@@' in n)
    require(defaults.get('gamma') == base and f'pow@{base}' in system, 'Unexpected native libm ABI')
    env, paths = extract_fenv(cc, native, defaults, work, relink, arch)
    target = version_files(system, defaults, math, env, relink, arch)
    shutil.copyfile(Path(__file__).with_name('hybrid-compat.c'), relink / 'hybrid-compat.c')
    compile_flags = ['-std=c99', '-O3', '-fPIC', '-fno-builtin', '-fno-fast-math', '-frounding-math',
                     '-fmath-errno', '-ffp-contract=off', '-ffp-exception-behavior=strict', '-fno-strict-aliasing',
                     '-ffunction-sections', '-fdata-sections', '-fno-lto',
                     '-mllvm', '--regalloc-enable-advisor=release', '-mllvm', '--enable-local-reassign=true',
                     '-c', 'hybrid-compat.c', '-o', 'compat.o']
    link = ['-fno-lto', '-fuse-ld=bfd', '--rtlib=libgcc', '-static-libgcc', '-shared',
            '-Wl,-z,defs,-z,text,-z,now,-z,relro,-z,noexecstack,-soname,libm.so.6',
            '-Wl,--version-script=public.map,--no-undefined-version,-Map=link.map',
            '-Wl,--whole-archive', 'math.a', '-Wl,--no-whole-archive', *paths,
            'compat.o', '-o', '../libm.so.6']
    run(*cc, *compile_flags, cwd=relink)
    run(*cc, *link, cwd=relink)
    dso = out / 'libm.so.6'
    dynamic_imports, needed = audit(dso, target, system, relink, arch)
    link_map = (relink / 'link.map').read_text()
    gcc_members = sorted(set(re.findall(r'libgcc(?:_eh)?\.a\([^()\n]+\)', link_map)))
    helpers = {n for n in imports if re.fullmatch(r'__(?:\w*tf\w*|mul[sdxt]c3)', n)}
    local = {s.name for _, s in symbols(dso) if s.section.isdigit() and s.bind == 'LOCAL'}
    require(gcc_members and helpers <= local, f'Missing local runtime helpers: {helpers - local}')
    if arch == 'arm':
        require({'__addtf3', '__multf3'} <= helpers, 'Missing binary128 helper references')
    record.update(prepare=prepare, compile=['clang', *cc[1:], *compile_flags], link=['clang', *cc[1:], *link], needed=needed,
                  math_imports=sorted(imports), dso_imports=dynamic_imports, libgcc_members=gcc_members)
    (relink / 'build.json').write_text(json.dumps(record, indent=2, sort_keys=True) + '\n')
    (relink / 'link.map').unlink()  # contains builder paths
    (relink / 'math.a').unlink()
    (relink / 'compat.o').unlink()
    print(f'{cpu}: {len(math)} static functions; {len(paths)} fenv objects; {len(target)}/{len(system)} ABI entries')


if __name__ == '__main__':
    _, axis, compiler, source, destination = sys.argv
    dest = Path(destination).absolute()
    require(not dest.exists() and not dest.is_symlink(), 'Expected a fresh output directory')
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        root = Path(tmp)
        driver = Path(shutil.which(compiler) or compiler).absolute()
        build(axis, driver, Path(source).resolve(strict=True), root / 'out', root)
        (root / 'out').rename(dest)
