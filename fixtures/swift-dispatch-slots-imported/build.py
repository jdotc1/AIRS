#!/usr/bin/env python3
"""Build the images of witness table patterns and resilient conformances of protocols in another module. Maintainer script; needs Xcode.

    python3 -B build.py --output BUILD

The sources are compiled, linked and stripped, never loaded or run. images/ receives the stripped
Client images, truth/ what the unstripped twin and the compiler's IR say about each pattern, without a
metadata reader: its address, the number of words the IR gives it, and what dyld_info and nm say
stands at each word behind the first. expected/ is written by the reference reader.
"""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SETTINGS = {'o': ('-O', 'arm64'), 'onone': ('-Onone', 'arm64'),
            'o-arm64e': ('-O', 'arm64e'), 'onone-arm64e': ('-Onone', 'arm64e')}
# Resilient conformances: the protocols of another image, or of a module linked into the same one.
RESILIENT = {'resilient-' + name: (*setting, False) for name, setting in SETTINGS.items()}
RESILIENT['resilient-local'] = ('-O', 'arm64', True)


def run(*arguments):
    return subprocess.run(arguments, cwd=HERE, check=True, capture_output=True, text=True).stdout


def build(name, optimization, architecture, work):
    work.mkdir(parents=True, exist_ok=True)
    common = ['xcrun', 'swiftc', '-swift-version', '6', '-target', architecture + '-apple-macos27.0',
              '-parse-as-library', optimization, '-module-cache-path', str(work / 'module-cache'),
              '-file-prefix-map', f'{HERE}=.']

    def linker(leaf):
        values = ['-reproducible', '-install_name', '@rpath/' + leaf]
        return [item for value in values for item in ('-Xlinker', value)]

    run(*common, '-module-name', 'Base', '-emit-module', '-emit-module-path', str(work / 'Base.swiftmodule'),
        '-emit-library', 'sources/Base.swift', *linker('libBase'), '-o', str(work / 'libBase.dylib'))
    client = [*common, '-module-name', 'Client', '-I', str(work), 'sources/Client.swift']
    full, stripped = work / 'client', HERE / 'images' / (name + '.macho')
    run(*client, '-emit-library', '-L', str(work), '-lBase', *linker('client'), '-o', str(full))
    ir = run(*client, '-emit-ir')
    stripped.write_bytes(full.read_bytes())
    run('xcrun', 'strip', '-S', '-x', str(stripped))
    data = stripped.read_bytes()
    assert not any(folder in data for folder in (b'/Users', b'/private', b'/var/folders')), name

    symbols = {}
    for line in run('xcrun', 'nm', '-n', str(full)).splitlines():
        parts = line.split()
        if len(parts) == 3:
            symbols.setdefault(int(parts[0], 16), []).append(parts[2])
    fixups = {}
    for line in run('xcrun', 'dyld_info', '-fixups', str(full)).splitlines():
        found = re.match(r'\s*__\w+\s+__\w+\s+(0x[0-9A-Fa-f]+)\s.*?\b(rebase|auth-rebase)\s+(0x[0-9A-Fa-f]+)', line)
        if found:
            fixups[int(found[1], 16)] = int(found[3], 16)
    sizes = {symbol: int(words) for symbol, words in re.findall(r'^@"(\$s[^"]*Wp)" = [^\n]*?\[(\d+) x ptr\]', ir, re.M)}
    patterns = []
    for address, names in sorted(symbols.items()):
        for symbol in names:
            if symbol[1:] in sizes:
                words = sizes[symbol[1:]]
                held = []
                for index in range(1, words):
                    target = fixups.get(address + 8 * index)
                    held.append([index, None if target is None else hex(target),
                                 sorted(symbols.get(target, [])) if target is not None else []])
                patterns.append({'address': hex(address), 'symbol': symbol, 'words': words, 'held': held})
    assert len(patterns) == 2, (name, patterns, sizes)
    (HERE / 'truth' / (name + '.json')).write_text(json.dumps(patterns, indent=1) + '\n')


def build_resilient(name, optimization, architecture, static, work):
    work.mkdir(parents=True, exist_ok=True)
    common = ['xcrun', 'swiftc', '-swift-version', '6', '-target', architecture + '-apple-macos27.0',
              '-parse-as-library', optimization, '-module-cache-path', str(work / 'module-cache'),
              '-file-prefix-map', f'{HERE}=.']
    linked = ['-Xlinker', '-reproducible', '-Xlinker', '-install_name', '-Xlinker']
    library = str(work / ('libLib.a' if static else 'libLib.dylib'))
    run(*common, '-module-name', 'Lib', '-enable-library-evolution', '-emit-module', '-emit-module-path',
        str(work / 'Lib.swiftmodule'), '-emit-library', *(['-static'] if static else linked + ['@rpath/libLib']),
        'sources/Lib.swift', '-o', library)
    full, stripped = work / 'resilient', HERE / 'images' / (name + '.macho')
    run(*common, '-module-name', 'Resilient', '-I', str(work), 'sources/Resilient.swift', '-emit-library',
        '-L', str(work), '-lLib', *linked, '@rpath/resilient', '-o', str(full))
    stripped.write_bytes(full.read_bytes())
    run('xcrun', 'strip', '-S', '-x', str(stripped))
    data = stripped.read_bytes()
    assert not any(folder in data for folder in (b'/Users', b'/private', b'/var/folders')), name
    symbols = {}
    for line in run('xcrun', 'nm', '-n', str(full)).splitlines():
        parts = line.split()
        if len(parts) == 3:
            symbols.setdefault(int(parts[0], 16), []).append(parts[2])
    truth = {key: {hex(address): sorted(n for n in names if n.endswith(ends))
                   for address, names in sorted(symbols.items()) if any(n.endswith(ends) for n in names)}
             for key, ends in (('accessors', ('PWb', 'PWT')), ('requirements', ('Tb', 'Tl', 'Tn')))}
    (HERE / 'truth' / (name + '.json')).write_text(json.dumps(truth, indent=1) + '\n')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    output = parser.parse_args().output.resolve()
    for name, (optimization, architecture) in SETTINGS.items():
        build(name, optimization, architecture, output / name)
    for name, setting in RESILIENT.items():
        build_resilient(name, *setting, output / name)
    spec = importlib.util.spec_from_file_location(
        'reader', HERE.parents[1] / 'scripts/swift_dispatch_slots_reference.py')
    reader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reader)
    for name in (*SETTINGS, *RESILIENT):
        document = reader.read_dispatch_slots((HERE / 'images' / (name + '.macho')).read_bytes())
        (HERE / 'expected' / (name + '.json')).write_bytes(reader.canonical(document))


if __name__ == '__main__':
    main()
