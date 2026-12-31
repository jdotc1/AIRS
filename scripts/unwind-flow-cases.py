#!/usr/bin/env python3
"""Build the image of fixtures/unwind-flow/cases.s, or compare the check with it.

    write   assemble and link the source and store the image, compressed, as cases.json
    check   assemble and link again and compare the conclusions with the source

The conclusions are stated in the source. Neither command takes them from the
analyzer, and nothing is run. Both need Xcode's command-line tools.
"""
import base64
import json
import re
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / 'fixtures' / 'unwind-flow'
sys.path.insert(0, str(ROOT / 'src'))


def stated(source):
    """{function: words of its `expect` line}"""
    found = {}
    for words, name in re.findall(r'^// expect (.+)\n(?:BEGIN|BARE) (\w+)$', source, re.MULTILINE):
        found['_' + name] = words.split()
    if len(found) != len(re.findall(r'^(?:BEGIN|BARE) ', source, re.MULTILINE)):
        raise SystemExit('A function has no expected conclusion')
    return found


def build():
    with tempfile.TemporaryDirectory() as folder:
        image = Path(folder) / 'cases'
        subprocess.run(['xcrun', 'clang', '-target', 'arm64-apple-macos27', '-dynamiclib', '-Wl,-undefined,dynamic_lookup',
                        '-Wl,-install_name,cases', '-Wl,-no_uuid', '-o', str(image), str(FOLDER / 'cases.s')],
                       check=True)
        return image.read_bytes()


def concluded(data):
    """{function: words, in the form of an `expect` line}"""
    from airs.compact import parse_compact_unwind
    from airs.macho import parse_macho
    from airs.macho_stubs import attribute_import_stubs
    from airs.types import Limits
    from airs.unwind_check import ImageCheck
    from airs.unwind_rules import FrameTable

    image = parse_macho(data, 'cases', Limits(), 'arm64')
    section = image.section('__TEXT', '__eh_frame')
    frames = FrameTable(image.bytes_at(section.address, section.size), section.address)
    checked = ImageCheck(image, parse_compact_unwind(image, Limits()).entries, attribute_import_stubs(image), frames)
    found = {}
    for function in image.functions:
        check = checked.checks[function.start]
        result = check.conclude()
        words = [result.verdict]
        if result.verdict == 'inconsistency':
            number = result.mismatch.register
            words.append('sp' if number == 31 else f'x{number}' if number < 31 else f'd{number - 64}')
        elif result.verdict == 'unresolved':
            words.append(result.reason)
        words += sorted(result.assumed)
        if check.left_out:
            words += ['leaves', *(f'x{n}' for n in check.left_out)]
        found[function.name] = words
    return found


def main():
    if sys.argv[1:] not in (['write'], ['check']):
        raise SystemExit(__doc__)
    data = build()
    if sys.argv[1] == 'write':
        text = base64.b64encode(zlib.compress(data, 9)).decode()
        (FOLDER / 'cases.json').write_text(json.dumps(
            {'source': 'cases.s', 'image': [text[i:i + 100] for i in range(0, len(text), 100)]}, indent=1) + '\n')
        print(f'{len(data)} bytes, {len(text)} stored')
        return
    expected, found = stated((FOLDER / 'cases.s').read_text()), concluded(data)
    wrong = [name for name in sorted(expected.keys() | found.keys()) if expected.get(name) != found.get(name)]
    for name in wrong:
        print(f'{name}: stated {expected.get(name)}, found {found.get(name)}')
    print(f'{len(expected)} functions, {len(wrong)} differences')
    raise SystemExit(bool(wrong))


if __name__ == '__main__':
    main()
