#!/usr/bin/env python3
"""Build the images of this folder. Maintainer script; needs Xcode.

One object of Relink.swift, and one of Initialization.swift, is linked twice, the second time with more code behind it, so that the code and the data
stand at other distances. imports.c is linked against a dylib of provider.c, once with chained fixups and once
with opcodes. The images are inspected as data and are never run. With --install they replace
the committed ones beside this script.
"""
from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import json
import subprocess
import shutil
import sys

HERE = Path(__file__).resolve().parent
_SPEC = importlib.util.spec_from_file_location('metadata_fixtures', HERE.parent / 'swift-runtime-metadata/build.py')
shared = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = shared
_SPEC.loader.exec_module(shared)
TARGET = shared.NEWEST
# The images of Classes.swift: name, architecture, optimisation.
CLASS_IMAGES = (('classes-onone', 'arm64', '-Onone'), ('classes-o', 'arm64', '-O'),
                ('classes-arm64e-onone', 'arm64e', '-Onone'), ('classes-arm64e-o', 'arm64e', '-O'))


def install(output, linked, name, options):
    stripped = output / f'{name}.macho'
    shutil.copyfile(linked, stripped)
    stripped.chmod(0o755)
    shared.run(['xcrun', 'strip', '-S', '-x', str(stripped)])
    data = stripped.read_bytes()
    if any(marker in data for marker in shared.FORBIDDEN):
        raise SystemExit(f'{name}: a local path marker is inside the stripped image')
    if options.install:
        (HERE / 'images').mkdir(exist_ok=True)
        shutil.copyfile(stripped, HERE / 'images' / stripped.name)
    print(name, len(data))


def classes(output, options):
    """Classes.swift against the resilient ClassBase.swift, and Classes.swift linked twice."""
    for name, arch, level in CLASS_IMAGES:
        target = TARGET.replace('arm64', arch, 1)
        work = output / name.replace('classes', 'work')
        work.mkdir(exist_ok=True)
        swift = ['xcrun', 'swiftc', '-swift-version', '6', '-target', target, '-parse-as-library', level, '-wmo',
                 '-module-cache-path', str(output / 'module-cache'), '-file-prefix-map', f'{HERE.parent}=.']
        shared.run([*swift, '-module-name', 'ClassBase', '-enable-library-evolution', '-emit-library',
                    '-emit-module', '-emit-module-path', str(work / 'ClassBase.swiftmodule'),
                    str(HERE / 'sources/ClassBase.swift'), '-Xlinker', '-reproducible', '-Xlinker', '-install_name',
                    '-Xlinker', '@rpath/classbase', '-o', str(work / 'classbase')])
        shared.run([*swift, '-module-name', 'Classes', '-I', str(work), '-emit-object',
                    str(HERE / 'sources/Classes.swift'), '-o', str(work / 'Classes.o')])
        pairs = [(name, ['Classes.o'])]
        if name == 'classes-arm64e-onone':
            pairs += [('classes-near', ['Classes.o']), ('classes-far', ['Classes.o', 'spacer.o'])]
            shared.run(['xcrun', 'clang', '-target', target, '-O1', '-c', str(HERE / 'sources/spacer.c'),
                        '-o', str(work / 'spacer.o')])
        for linked, objects in pairs:
            shared.run([*swift, '-module-name', 'Classes', '-emit-library', *(str(work / item) for item in objects),
                        str(work / 'classbase'), '-Xlinker', '-reproducible', '-Xlinker', '-install_name',
                        '-Xlinker', '@rpath/classes', '-o', str(work / linked)])
            install(output, work / linked, linked, options)


def contexts(output, install, source, table, endings):
    """The images of one source for two architectures and two levels, and in `table` where the unstripped build
    says each context descriptor without a list of its own starts and where the next symbol does."""
    truth = {}
    for arch in ('arm64', 'arm64e'):
        for level in ('-Onone', '-O'):
            stem = ''.join('-' + letter.lower() if letter.isupper() else letter for letter in source).strip('-')
            name = f'{stem}-{arch}{level.lower()}'
            linked = output / name
            shared.run(['xcrun', 'swiftc', '-swift-version', '6', '-target', f'{arch}-apple-macos27.0', level, '-wmo',
                        '-parse-as-library', '-module-name', source, '-module-cache-path',
                        str(output / 'module-cache'), '-file-prefix-map', f'{HERE}=.',
                        str(HERE / f'sources/{source}.swift'), '-emit-library', '-Xlinker', '-reproducible', '-Xlinker',
                        '-install_name', '-Xlinker', f'@rpath/{stem}', '-o', str(linked)])
            listed = subprocess.run(['xcrun', 'nm', '-n', str(linked)], check=True, capture_output=True, text=True).stdout
            symbols = sorted((int(line.split()[0], 16), line.split()[2]) for line in listed.splitlines()
                             if len(line.split()) == 3)
            found = []
            for position, (address, symbol) in enumerate(symbols):
                if symbol.startswith('_$s') and symbol.endswith(endings):
                    after = next((hex(other) for other, _ in symbols[position:] if other > address), None)
                    found.append({'address': hex(address), 'next': after, 'symbol': symbol[1:]})
            truth[name] = found
            stripped = output / f'{name}.macho'
            shutil.copyfile(linked, stripped)
            stripped.chmod(0o755)
            shared.run(['xcrun', 'strip', '-S', '-x', str(stripped)])
            data = stripped.read_bytes()
            if any(marker in data for marker in shared.FORBIDDEN):
                raise SystemExit(f'{name}: a local path marker is inside the stripped image')
            if install:
                shutil.copyfile(stripped, HERE / 'images' / stripped.name)
            print(name, len(data), len(found))
    if install:
        known = json.loads((HERE / table).read_text()) if (HERE / table).exists() else {}
        (HERE / table).write_text(json.dumps({**known, **truth}, indent=1, sort_keys=True) + '\n')


def gaps(output, install):
    """Gaps.swift and GapsAlone.swift, whose descriptors only code refers to."""
    for source in ('Gaps', 'GapsAlone'):
        contexts(output, install, source, 'gaps.json', ('MQ', 'MXX', 'MXE', 'MXM'))


def resilient(output, options):
    """Resilient.swift, whose classes inherit from the resilient ClassBase.swift."""
    for name, arch, level in CLASS_IMAGES:
        name = name.replace('classes', 'resilient')
        target = TARGET.replace('arm64', arch, 1)
        work = output / name.replace('resilient', 'base')
        work.mkdir(exist_ok=True)
        swift = ['xcrun', 'swiftc', '-swift-version', '6', '-target', target, '-parse-as-library', level, '-wmo',
                 '-module-cache-path', str(output / 'module-cache'), '-file-prefix-map', f'{HERE.parent}=.']
        shared.run([*swift, '-module-name', 'ClassBase', '-enable-library-evolution', '-emit-library',
                    '-emit-module', '-emit-module-path', str(work / 'ClassBase.swiftmodule'),
                    str(HERE / 'sources/ClassBase.swift'), '-Xlinker', '-reproducible', '-Xlinker', '-install_name',
                    '-Xlinker', '@rpath/classbase', '-o', str(work / 'classbase')])
        linked = work / name
        shared.run([*swift, '-module-name', 'Resilient', '-I', str(work), '-emit-library',
                    str(HERE / 'sources/Resilient.swift'), str(work / 'classbase'), '-Xlinker', '-reproducible',
                    '-Xlinker', '-install_name', '-Xlinker', '@rpath/resilient', '-o', str(linked)])
        install(output, linked, name, options)


def coroutines(output, install):
    """Coro.swift against CoroBase.swift, built with library evolution and coroutine accessors. coro.json states
    where the unstripped builds put their coroutine function pointers."""
    truth = {}
    for arch in ('arm64', 'arm64e'):
        for level in ('-Onone', '-O'):
            suffix = f'{arch}{level.lower()}'
            work = output / f'work-coro-{suffix}'
            work.mkdir(exist_ok=True)
            swift = ['xcrun', 'swiftc', '-swift-version', '6', '-target', f'{arch}-apple-macos27.0', level, '-wmo',
                     '-parse-as-library', '-enable-experimental-feature', 'CoroutineAccessors',
                     '-module-cache-path', str(output / 'module-cache'), '-file-prefix-map', f'{HERE}=.']
            shared.run([*swift, '-module-name', 'CoroBase', '-enable-library-evolution', '-emit-library',
                        '-emit-module', '-emit-module-path', str(work / 'CoroBase.swiftmodule'),
                        str(HERE / 'sources/CoroBase.swift'), '-Xlinker', '-reproducible', '-Xlinker', '-install_name',
                        '-Xlinker', '@rpath/corobase', '-o', str(work / 'corobase')])
            shared.run([*swift, '-module-name', 'Coro', '-I', str(work), '-emit-library', str(HERE / 'sources/Coro.swift'),
                        str(work / 'corobase'), '-Xlinker', '-reproducible', '-Xlinker', '-install_name', '-Xlinker',
                        '@rpath/coro', '-o', str(work / 'coro')])
            for name, linked in ((f'coro-base-{suffix}', work / 'corobase'), (f'coro-{suffix}', work / 'coro')):
                listed = subprocess.run(['xcrun', 'nm', '-n', str(linked)], check=True, capture_output=True,
                                        text=True).stdout
                truth[name] = [{'address': hex(int(line.split()[0], 16)), 'symbol': line.split()[2][1:]}
                               for line in listed.splitlines()
                               if len(line.split()) == 3 and line.split()[2].endswith(('Twc', 'Tu'))]
                stripped = output / f'{name}.macho'
                shutil.copyfile(linked, stripped)
                stripped.chmod(0o755)
                shared.run(['xcrun', 'strip', '-S', '-x', str(stripped)])
                data = stripped.read_bytes()
                if any(marker in data for marker in shared.FORBIDDEN):
                    raise SystemExit(f'{name}: a local path marker is inside the stripped image')
                if install:
                    shutil.copyfile(stripped, HERE / 'images' / stripped.name)
                print(name, len(data), len(truth[name]))
    if install:
        (HERE / 'coro.json').write_text(json.dumps(truth, indent=1, sort_keys=True) + '\n')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--install', action='store_true')
    parser.add_argument('--gaps', action='store_true', help='only the images of Gaps.swift and GapsAlone.swift')
    arguments = parser.parse_args()
    output = arguments.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if arguments.gaps:
        gaps(output, arguments.install)
        return 0
    swift = ['xcrun', 'swiftc', '-swift-version', '6', '-target', TARGET, '-parse-as-library',
             '-module-name', 'Relink', '-Onone', '-module-cache-path', str(output / 'module-cache')]
    for source in ('Relink', 'Initialization'):
        module = [*swift]
        module[module.index('Relink')] = source
        shared.run([*module, '-file-prefix-map', f'{HERE.parent}=.', '-wmo', '-emit-object',
                    str(HERE / f'sources/{source}.swift'), '-o', str(output / f'{source}.o')])
    shared.run(['xcrun', 'clang', '-target', TARGET, '-O1', '-c', str(HERE / 'sources/spacer.c'),
                '-o', str(output / 'spacer.o')])
    for name, objects in (('relink-near', ['Relink.o']), ('relink-far', ['Relink.o', 'spacer.o']),
                          ('initialization-near', ['Initialization.o']),
                          ('initialization-far', ['Initialization.o', 'spacer.o'])):
        linked = output / name
        shared.run([*swift, '-emit-library', *(str(output / item) for item in objects),
                    '-Xlinker', '-reproducible', '-Xlinker', '-install_name', '-Xlinker', '@rpath/relink',
                    '-o', str(linked)])
        stripped = output / f'{name}.macho'
        shutil.copyfile(linked, stripped)
        stripped.chmod(0o755)
        shared.run(['xcrun', 'strip', '-S', '-x', str(stripped)])
        data = stripped.read_bytes()
        if any(marker in data for marker in shared.FORBIDDEN):
            raise SystemExit(f'{name}: a local path marker is inside the stripped image')
        if arguments.install:
            (HERE / 'images').mkdir(exist_ok=True)
            shutil.copyfile(stripped, HERE / 'images' / stripped.name)
        print(name, len(data))
    contexts(output, arguments.install, 'Opaque', 'opaque.json', ('MQ', 'MXX', 'MXE'))
    gaps(output, arguments.install)
    coroutines(output, arguments.install)
    linked = output / 'old-pointers'
    shared.run(['xcrun', 'swiftc', '-swift-version', '6', '-target', 'arm64e-apple-macos11', '-O',
                '-parse-as-library', '-module-name', 'OldPointers', '-module-cache-path', str(output / 'module-cache'),
                '-file-prefix-map', f'{HERE}=.', str(HERE / 'sources/OldPointers.swift'), '-emit-library',
                '-Xlinker', '-reproducible', '-Xlinker', '-install_name', '-Xlinker', '@rpath/old-pointers',
                '-o', str(linked)])
    stripped = output / 'old-pointers.macho'
    shutil.copyfile(linked, stripped)
    stripped.chmod(0o755)
    shared.run(['xcrun', 'strip', '-S', '-x', str(stripped)])
    data = stripped.read_bytes()
    if any(marker in data for marker in shared.FORBIDDEN):
        raise SystemExit('old-pointers: a local path marker is inside the stripped image')
    if arguments.install:
        shutil.copyfile(stripped, HERE / 'images' / stripped.name)
    print('old-pointers', len(data))
    clang = ['xcrun', 'clang', '-target', TARGET, '-O1', f'-ffile-prefix-map={HERE}=.', '-dynamiclib',
             '-Wl,-reproducible']
    provider = output / 'libprovider.dylib'
    shared.run([*clang, str(HERE / 'sources/provider.c'), '-Wl,-install_name,@rpath/libprovider.dylib',
                '-o', str(provider)])
    for name, options in (('imports-chained', []), ('imports-opcodes', ['-Wl,-no_fixup_chains'])):
        linked = output / name
        shared.run([*clang, str(HERE / 'sources/imports.c'), str(provider), *options,
                    '-Wl,-install_name,@rpath/imports', '-o', str(linked)])
        stripped = output / f'{name}.macho'
        shutil.copyfile(linked, stripped)
        stripped.chmod(0o755)
        shared.run(['xcrun', 'strip', '-S', '-x', str(stripped)])
        data = stripped.read_bytes()
        if any(marker in data for marker in shared.FORBIDDEN):
            raise SystemExit(f'{name}: a local path marker is inside the stripped image')
        if arguments.install:
            shutil.copyfile(stripped, HERE / 'images' / stripped.name)
        print(name, len(data))
    classes(output, arguments)
    resilient(output, arguments)
    return 0


if __name__ == '__main__':
    sys.exit(main())
