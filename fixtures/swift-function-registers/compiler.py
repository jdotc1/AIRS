#!/usr/bin/env python3
"""Extract the bodies, live-ins and recorded saves of the owned Swift examples.

Supply the final machine IR, symbol listing and object disassembly described in README.md.
No program is loaded. There is no register reader in this step.
"""
import json
from pathlib import Path
import re
import sys


def bodies(symbols, listing):
    names = {int(a, 16): n for a, n in re.findall(r'^([0-9a-f]+) [Tt] _(\w+)$', symbols, re.M)}
    if not names or 'RELOC' in listing:
        raise ValueError('Need text symbols and no relocations')
    result = {}
    here = min(names)
    for address, word in re.findall(r'^\s*([0-9a-f]+):\s+([0-9a-f]{8})\s', listing, re.M):
        if int(address, 16) != here:
            raise ValueError('Noncontiguous code')
        if here in names:
            current = names[here]
            result[current] = []
        result[current].append(int(word, 16))
        here += 4
    if len(result) != len(names):
        raise ValueError('Missing symbols')
    return result


def live_ins(mir, prefix='sample_'):
    found = {}
    for member in mir.split('\n---\nname:')[1:]:
        name, body = member.strip().split('\n', 1)
        section = re.search(r'^liveins:(.*?)^frameInfo:', body, re.M | re.S)
        if section is None or not name.startswith(prefix):
            raise ValueError('Missing machine IR or unexpected name')
        if not re.search(r'^\s+RET[_\w]*\b', body, re.M) or (prefix == 'sample_' and 'callee-saved-register:' in body):
            raise ValueError('Expected a leaf without callee saves')
        registers = []
        for reg in re.findall(r"reg: '\$(\w+)'", section[1]):
            if not re.fullmatch(r'[wxsdqv]\d+', reg):
                raise ValueError('Unexpected register')
            registers.append(('x' if reg[0] in 'wx' else 'v') + reg[1:])
        found[name] = sorted(registers, key=lambda r: (r[0] == 'v', int(r[1:])))
    return found


def samples(work):
    code = bodies((work / 'samples.nm').read_text(), (work / 'samples.s').read_text())
    inputs = live_ins((work / 'samples.mir').read_text())
    if code.keys() != inputs.keys() or len(code) != 10:
        raise ValueError('Compiler records differ')
    return {name: {'words': words, 'liveIns': inputs[name]} for name, words in code.items()}


def frames(work):
    """The linked text is self-contained. Keep relative call distances unchanged."""
    listing = (work / 'frames.s').read_text()
    code = bodies((work / 'frames.nm').read_text(), listing)
    mir = (work / 'frames.mir').read_text()
    live = live_ins(mir, 'frame_')
    if list(code) != ['frame_leaf', 'frame_one', 'frame_two'] or code.keys() != live.keys():
        raise ValueError('Missing direct caller or leaf')
    if len(re.findall(r'\bbl\s+0x[\da-f]+ <_frame_leaf>', listing)) != 3:
        raise ValueError('Expected three calls of the local leaf')
    result = {}
    for member in mir.split('\n---\nname:')[1:]:
        name, body = member.strip().split('\n', 1)
        saved = re.findall(r"callee-saved-register: '\$(\w+)', callee-saved-restored: true", body)
        wanted = set() if name == 'frame_leaf' else {'lr', 'fp', 'x19', 'x20', 'd8', 'd9'}
        if set(saved) != wanted:
            raise ValueError('The saves changed')
        result[name] = {'words': code[name], 'liveIns': live[name], 'saved': sorted(saved)}
    return {name: result[name] for name in code}


if __name__ == '__main__':
    work = Path(sys.argv[1])
    print(json.dumps(frames(work) if '--frames' in sys.argv else samples(work), indent=2))
