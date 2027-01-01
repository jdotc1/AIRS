#!/usr/bin/env python3
"""Build the images of witness table instantiators. Maintainer script; needs Xcode.

    python3 -B build.py --output BUILD

The sources are compiled, linked and stripped, never loaded or run. images/ receives the stripped
Client images, truth/ what nm says of each unstripped twin: its instantiators and descriptors.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
SETTINGS = {'o': ('-O', 'arm64'), 'onone': ('-Onone', 'arm64'), 'osize': ('-Osize', 'arm64'),
            'o-arm64e': ('-O', 'arm64e'), 'onone-arm64e': ('-Onone', 'arm64e')}


# A local helper with a cache gives the table: Cached.swift against a resilient Res.swift.
CACHED = {'cached-' + name: SETTINGS[name] for name in ('o', 'onone', 'o-arm64e', 'onone-arm64e')}


def run(*arguments):
    return subprocess.run(arguments, cwd=HERE, check=True, capture_output=True, text=True).stdout


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True, type=Path)
    output = parser.parse_args().output.resolve()
    for name, (optimization, architecture) in {**SETTINGS, **CACHED}.items():
        work = output / name
        work.mkdir(parents=True, exist_ok=True)
        common = ['xcrun', 'swiftc', '-swift-version', '6', '-target', architecture + '-apple-macos27.0',
                  '-parse-as-library', optimization, '-module-cache-path', str(work / 'module-cache'),
                  '-file-prefix-map', f'{HERE}=.']
        linked = ['-Xlinker', '-reproducible', '-Xlinker', '-install_name', '-Xlinker']
        library, source = ('Res', 'Cached') if name in CACHED else ('Base', 'Client')
        resilient = ['-enable-library-evolution'] if name in CACHED else []
        run(*common, *resilient, '-module-name', library, '-emit-module', '-emit-module-path',
            str(work / f'{library}.swiftmodule'), '-emit-library', f'sources/{library}.swift', *linked,
            f'@rpath/lib{library}', '-o', str(work / f'lib{library}.dylib'))
        full, stripped = work / 'client', HERE / 'images' / (name + '.macho')
        run(*common, '-module-name', 'Client', '-I', str(work), f'sources/{source}.swift', '-emit-library',
            '-L', str(work), f'-l{library}', *linked, '@rpath/client', '-o', str(full))
        stripped.write_bytes(full.read_bytes())
        run('xcrun', 'strip', '-S', '-x', str(stripped))
        assert not any(folder in stripped.read_bytes() for folder in (b'/Users', b'/private', b'/var/folders')), name
        truth = {}
        for line in run('xcrun', 'nm', '-n', str(full)).splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[2].endswith(('WI', 'Mc', 'WL', 'WlTm', 'VMa')):
                truth[parts[2]] = hex(int(parts[0], 16))
        (HERE / 'truth' / (name + '.json')).write_text(json.dumps(truth, indent=1) + '\n')


if __name__ == '__main__':
    main()
