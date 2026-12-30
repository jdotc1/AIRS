#!/usr/bin/env python3
"""Ad-hoc sign the staged private Python again after its files were changed.

arm64 macOS kills code whose signature no longer matches its bytes. This is a
local execution signature, not distribution signing or notarization.
"""
from __future__ import annotations
import argparse
from pathlib import Path
import subprocess
import sys

MAGIC = (b'\xcf\xfa\xed\xfe', b'\xce\xfa\xed\xfe', b'\xca\xfe\xba\xbe', b'\xca\xfe\xba\xbf',
         b'\xfe\xed\xfa\xcf', b'\xfe\xed\xfa\xce')


def codesign(path: Path, *options: str):
    result = subprocess.run(['/usr/bin/codesign', *options, str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        raise ValueError(f'codesign {options[0]} failed for {path}: {result.stderr.strip()}')


def deepest_first(paths):
    return sorted(sorted(paths), key=lambda path: len(path.parts), reverse=True)


def is_code(path: Path) -> bool:
    if path.is_symlink() or not path.is_file():
        return False
    with path.open('rb') as source:
        return source.read(4) in MAGIC


def sign(framework: Path):
    if framework.name != 'Python.framework' or framework.is_symlink() or not framework.is_dir():
        raise ValueError(f'Expected a staged Python.framework directory: {framework}')
    # The prepared runtime omits these tools, and strict verification rejects their dangling aliases.
    for name in ('idle3', 'pydoc3'):
        alias = framework / 'Versions/3.15/bin' / name
        if alias.is_symlink() and not alias.exists():
            alias.unlink()
    images = deepest_first(path for path in framework.rglob('*') if is_code(path))
    if not images:
        raise ValueError(f'No native code found to sign in {framework}')
    nested = deepest_first(path for path in framework.rglob('*') if not path.is_symlink()
                           and path.is_dir() and path.suffix in ('.app', '.framework'))
    # Inside out: each enclosing seal records the signatures already made within it.
    items = [*images, *nested, framework]
    for item in items:
        codesign(item, '--force', '--sign', '-')
    # Verify only after all signing, since a later seal must not disturb an earlier one.
    for item in items:
        codesign(item, '--verify', '--strict')
    return len(images), len(nested)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--framework', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        images, nested = sign(args.framework)
    except (OSError, ValueError) as error:
        print(f'Cannot sign the staged private Python runtime: {error}', file=sys.stderr)
        return 1
    print(f'Ad-hoc signed and verified {images} Mach-O files, {nested} nested bundles and the Python framework.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
