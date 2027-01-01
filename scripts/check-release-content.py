#!/usr/bin/env python3
"""Check newly assembled owned content; runtime/archive acceptance is separate."""
import importlib.util
import re
import struct
import sys
from pathlib import Path

_spec = importlib.util.spec_from_file_location('publication_gate', Path(__file__).with_name('publication_gate.py'))
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

# Switches that exist only in debug builds; a release executable must not name them.
DEBUG_ONLY_SWITCHES = (b'AIRS_SETTINGS_REVIEW', b'AIRS_ENGINE_BOOTSTRAP')
MACHO_64 = b'\xcf\xfa\xed\xfe'


def without_signatures(data):
    """Blank the embedded code signature, which names its signer, in thin and universal Mach-O."""
    starts = [0]
    if data[:4] == b'\xca\xfe\xba\xbe' and len(data) >= 8:
        count = struct.unpack_from('>I', data, 4)[0]
        starts = [struct.unpack_from('>I', data, 16 + 20 * index)[0]
                  for index in range(min(count, 16)) if 28 + 20 * index <= len(data)]
    result = bytearray(data)
    for start in starts:
        if data[start:start + 4] != MACHO_64 or start + 32 > len(data):
            continue
        commands, cursor = struct.unpack_from('<I', data, start + 16)[0], start + 32
        for _ in range(commands):
            if cursor + 8 > len(data):
                break
            kind, size = struct.unpack_from('<2I', data, cursor)
            if kind == 0x1d and cursor + 16 <= len(data):
                offset, length = struct.unpack_from('<2I', data, cursor + 8)
                end = min(start + offset + length, len(data))
                result[start + offset:end] = bytes(max(0, end - start - offset))
            if size < 8:
                break
            cursor += size
    return bytes(result)


def lumen_source_patterns():
    """Markers that must not be in the linked package sources."""
    return [re.compile(rb"/Users" rb"/|/home" rb"/", re.I),
                re.compile(rb"\b(?:codex|claude|chatgpt|openai|anthropic|llm)\b", re.I),
                re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}"),
                re.compile(rb"sk-(?:proj-)?[A-Za-z0-9_-]{24,}"),
                re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")]


def check_public_lumen_source(root):
    """Inspect the pinned public package inputs linked into AIRS, not its development tree."""
    patterns = lumen_source_patterns()
    # Keyboard guidance such as ↑/↓/Home/End is not an absolute home directory.
    patterns[0] = re.compile(rb'/(?:Users|home)/[^/\x00\s]+/', re.I)
    inputs = [root / 'Package.swift', root / 'LICENSE', root / 'Sources' / 'LumenTokens', root / 'Sources' / 'LumenUI']
    for item in inputs:
        if item.is_symlink() or not item.exists():
            raise ValueError(f'Missing or linked Lumen input: {item.name}')
    count = 0
    for item in inputs:
        entries = [item] if item.is_file() else item.rglob('*')
        for entry in entries:
            relative = entry.relative_to(root)
            if entry.is_symlink() or any(part.startswith('.') for part in relative.parts):
                raise ValueError(f'Unexpected hidden file or symlink: {relative}')
            if entry.is_file():
                if any(pattern.search(entry.read_bytes()) for pattern in patterns):
                    raise ValueError(f'Publication marker in Lumen source: {relative}')
                count += 1
    if count < 4:
        raise ValueError('Missing Lumen source payload')
    print(f'Public Lumen source content check passed: {count} files.')


def check(app):
    contents = app / 'Contents'
    if not (contents / 'Info.plist').is_file():
        raise ValueError('Expected an assembled AIRS.app')
    forbidden_names = {'.DS_Store', '.git', '.env', 'runtime-receipt.json'}
    # Upstream frameworks and signatures are qualified separately; all else is ours.
    upstream = contents / 'Frameworks'
    patterns = [re.compile(pattern) for pattern in gate.PATH_PATTERNS]
    patterns += [re.compile(rb'gh[pousr]_[A-Za-z0-9]{30,}'),
                 re.compile(rb'sk-(?:proj-)?[A-Za-z0-9_-]{24,}'),
                 re.compile(rb'-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----')]
    private = gate.use_private_list(Path(__file__).resolve().parent)
    failures = []
    count = 0
    # Inventory only: do not rehash, execute or requalify the sealed runtime.
    for item in contents.rglob('*'):
        relative = item.relative_to(app)
        if item.name in forbidden_names:
            failures.append(f'Unshippable development file: {relative}')
        if item.is_symlink() or item.is_relative_to(upstream) or '_CodeSignature' in relative.parts:
            continue
        try:
            gate.inspect_private_names(str(relative).encode(), 'file name')
        except gate.GateError:
            failures.append('Private name in a file name (name withheld)')
        if not item.is_file():
            continue
        count += 1
        data = without_signatures(item.read_bytes())
        # Never print matching bytes: they could be a credential or a private name.
        if any(pattern.search(data) for pattern in patterns):
            failures.append(f'Private path or credential marker: {relative}')
        try:
            gate.inspect_private_names(data, 'content', relative.as_posix())
        except gate.GateError:
            failures.append(f'Private name: {relative}')
        if item.is_relative_to(contents / 'MacOS') and any(name in data for name in DEBUG_ONLY_SWITCHES):
            failures.append(f'Debug-only switch in a release executable: {relative}')
    if failures:
        raise ValueError('\n'.join(failures))
    note = f'private names checked against {private} local expressions' if private else gate.NO_PRIVATE_LIST
    print(f'Release content check passed: {count} files; staged runtime/archive acceptance remains separate. {note}')


if __name__ == '__main__':
    try:
        if sys.argv[1] == '--public-lumen-source':
            check_public_lumen_source(Path(sys.argv[2]))
        else:
            check(Path(sys.argv[1]))
    except (IndexError, OSError, ValueError) as error:
        sys.exit(str(error))
