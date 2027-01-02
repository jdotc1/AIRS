#!/usr/bin/env python3
"""The score of contract section 9 item 3 for Swift slot calls, against the compiler.

    python3 swift_slot_calls_truth.py [--verbose] [IMAGE_NAME...]

The truth is per branch address: fixtures/swift-slot-calls/truth/<image>.json.
A `proven` row is right when what it states agrees with the dispatch at its
address, else wrong; a row at an address without any truth is `untied`.
`function` rows are scored by score_functions of fixtures/swift-slot-calls/truth.py;
context rows are counted apart as well, and their `contextFrom` is held against the truth's.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'fixtures/swift-slot-calls'
KINDS = {'classMetadata': 'class', 'protocolWitness': 'protocolWitness', 'valueWitness': 'valueWitness'}
TABLES = ('class', 'protocolWitness', 'valueWitness', 'noSlot', 'jumpTable', 'indicated')
SETTINGS = ('onone', 'o', 'osize', 'arm64e', 'library', 'macos11', 'opcodes', 'nowmo')
# Accessors of types that a mangled name writes as a standard substitution.
STANDARD = {'$sSqMa': 'Optional', '$sScPMa': 'TaskPriority'}
# How the truth names the values of `contextFrom`. Its `neighbour` and `none` are no value of the contract, so
# they equal none; `unsettled` says that the truth has no answer.
CONTEXT_FROM = {'receiver': 'argument', 'own context': 'ownContext'}
CONTEXT_COLUMNS = ('right', 'wider', 'wrong', 'untied')
# The answers at the branches that go through no slot: the first six add up to the right ones.
FUNCTION_COLUMNS = {'closed': 'Function, closed: right', 'context': 'Context rows: right',
                    'complete': 'Function, complete: right', 'open': 'Function, open: right', 'jumps': 'Jumps: right', 'constant': 'Constant',
                    'wider': 'Wider', 'wrong': 'Wrong', 'untied': 'Untied', 'unknown': 'Unknown',
                    'notFound': 'Not found'}
COLUMNS = ('right', 'wrong', 'unknown', 'notFound', 'closedRight', 'closedWrong', 'untied')
# `signed` (§8.2) is counted apart; `gap` is a branch of which the truth does not state the signing.
SIGNED_COLUMNS = ('right', 'wrong', 'unknown', 'notFound', 'gap')

def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


R = _load('swift_slot_calls_reference', ROOT / 'scripts/swift_slot_calls_reference.py')
FUNCTIONS = _load('swift_slot_calls_fixture_truth', FIXTURES / 'truth.py')


def image_names() -> list:
    return sorted(path.stem for path in (FIXTURES / 'truth').glob('*.json'))


def load_truth(name: str) -> dict:
    return json.loads((FIXTURES / 'truth' / (name + '.json')).read_text())


def document_of(name: str) -> dict:
    return json.loads((FIXTURES / 'expected' / (name + '.json')).read_text())


def type_names(name: str) -> dict:
    metadata = R.M.read_image((FIXTURES / 'images' / (name + '.macho')).read_bytes())
    return {entry['address']: entry.get('name', '').split('.')[-1] for entry in metadata['types']}


def faults(row: dict, truth: dict, names: dict) -> list:
    """What a proven row states that the dispatch does not, as (kind, text)."""
    if not truth.get('throughSlot'):
        return [('noSlot', 'not a slot call')]
    found = []
    if row.get('basis') == 'genericArgument':
        # The load of the argument stands before those of the table and, for a value witness, of the metadata's table.
        chain, at = row.get('loads', []), 3 if row['table'] == 'valueWitness' else 2
        if not truth.get('genericArgument'):
            found.append(('genericArgument', 'no generic argument here'))
        elif len(chain) < at or chain[-at]['offset'] != truth['offset']:
            found.append(('genericArgument', 'the argument is at %s' % truth['offset']))
    if row['table'] != KINDS.get(truth['table']):
        found.append(('table', 'table'))
    if row['offset'] != truth['slotOffset']:
        found.append(('offset', 'offset'))
    # A set of what the callers pass is held against what the callers pass, where the truth has it.
    given = truth.get('passed') if str(row.get('basis', '')).startswith('passed') else None
    if given is None and ('base' in row or 'baseSymbol' in row):
        stated = names.get(row.get('base'), row.get('baseSymbol'))
        # A type outside the image is named by the symbol of its accessor, not by a name of the image's types.
        outside = re.fullmatch(r'\$s.*?%d%s[VOC]Ma' % (len(truth['baseType'] or ''), re.escape(truth['baseType'] or '')),
                               str(stated))
        if 'base' not in row and STANDARD.get(stated) == truth['baseType']:  # a standard substitution
            stated = truth['baseType']
        if outside and 'base' not in row:
            stated = truth['baseType']
        if stated != truth['baseType']:
            found.append(('base', 'base %s not %s' % (stated, truth['baseType'])))
    if given is None and 'exact' in row and row['exact'] != truth['exactType']:
        found.append(('exact', 'exact'))
    record = row.get('record')
    coroutine = '!modify' in truth['declaration'] or '!read' in truth['declaration']
    if truth['async'] != (record == 'async') or record == 'coroutine' and not coroutine:
        found.append(('record', 'record %s' % record))
    wanted = {address for address, _ in truth['targets'] if address is not None}
    stated = set(row['targets'])
    if not stated <= wanted:
        found.append(('targets', 'targets not in truth: %s' % sorted(stated - wanted)))
    if given is not None:
        found += passed_faults(row, given, stated, names)
    elif row['closed']:
        if stated != wanted or any(address is None for address, _ in truth['targets']):
            found.append(('closed', 'closed, truth has %s' % sorted(wanted)))
        if not truth['closed']:
            found.append(('open', 'closed, truth says open'))
    return found


def passed_faults(row: dict, given: dict, targets: set, names: dict) -> list:
    """Where a row's set differs from what the callers pass."""
    found = []
    wanted = {item['type'] for item in given['list']}
    bases = row.get('bases', [row['base']] if 'base' in row else [])
    held = {names.get(base) for base in bases}
    if bases and (not wanted <= held or given['complete'] and held != wanted):
        found.append(('passed', 'bases %s not %s' % (sorted(map(str, held)), sorted(wanted))))
    if row.get('exact') and not all(item['exact'] for item in given['list']):
        found.append(('exact', 'exact'))
    if row['closed']:
        passed = {address for address, _ in given['targets'] if address is not None}
        outside = given.get('outsideImage') or any(address is None for address, _ in given['targets'])
        if not given['complete'] or outside or targets != passed:
            found.append(('closed', 'closed, the callers give %s%s%s' % (
                sorted(passed), '' if given['complete'] else ', not complete',
                ', and a target outside the image' if outside else '')))
    return found


def indicated_faults(row: dict, truth: dict) -> list:
    """What an indicated row states that the dispatch does not."""
    if not truth.get('throughSlot'):
        return ['not a slot call']
    found = []
    if row['table'] != KINDS.get(truth['table']):
        found.append('table')
    if row['offset'] != truth['slotOffset']:
        found.append('offset')
    if truth['async'] != (row.get('record') == 'async'):
        found.append('record %s' % row.get('record'))
    return found


def context_from_fault(row: dict, record: dict) -> str | None:
    """Where a row and the truth both say where the context comes from, they say the same."""
    given = record.get('contextFrom', 'unsettled')
    if 'contextFrom' not in row or given == 'unsettled' or row['contextFrom'] == CONTEXT_FROM.get(given, given):
        return None
    return 'contextFrom %s, truth has %s' % (row['contextFrom'], given)


def score_contexts(document: dict, truth: dict, functions: dict) -> tuple:
    """(counts, wrong) of the context rows, and of `contextFrom`, beside the score of all `function` rows."""
    records = {record['address']: record for record in truth['records']}
    failed, wider = {address for address, _ in functions['wrong']}, set(functions['wider'])
    counts, wrong = dict.fromkeys(CONTEXT_COLUMNS, 0), []
    for row in document['calls']:
        address = row['address']
        record = records.get(address)
        fault = context_from_fault(row, record) if record else None
        if fault:
            wrong.append((address, fault))
        if 'contextBy' not in row:
            continue
        counts['wrong' if fault or address in failed
               # A functionValue record identifies the call but says nothing about its targets.
               else 'untied' if record is None or record.get('set') != 'closed'
               else 'wider' if address in wider else 'right'] += 1
    return counts, wrong


def function_columns(document: dict, truth: dict, functions: dict, contexts: dict, faulty: list) -> dict:
    """The score of score_functions with its right rows taken apart; a row whose `contextFrom` is wrong is wrong."""
    total = dict(functions['counts'])
    failed, wider = {address for address, _ in functions['wrong']}, set(functions['wider'])
    unsettled = {record['address'] for record in truth['records'] if record.get('set') == 'unsettled'}
    for address in {address for address, _ in faulty} - failed:
        total['wider' if address in wider else 'untied' if address in unsettled else 'right'] -= 1
        total['wrong'] += 1
        failed.add(address)
    apart = failed | wider
    rows = {row['address']: row for row in document['calls']}
    found = {'closed': 0, 'context': contexts['right'], 'complete': 0, 'open': 0, 'jumps': 0,
             'constant': total['constant']}
    for record in truth['records']:
        row = rows.get(record['address'], {})
        if row.get('address') in apart or record.get('kind') not in ('function', 'asyncReturn', 'asyncDirect'):
            continue
        if row.get('state') == 'function' and row.get('complete'):
            found['complete'] += record['set'] != 'unsettled'
        elif row.get('state') == 'function' and not row.get('closed'):
            found['open'] += 1
        elif row.get('state') == 'function' and record['set'] != 'unsettled' and 'contextBy' not in row:
            found['closed'] += 1
        elif row.get('reason') == record['kind'] == 'asyncReturn' \
                or row.get('reason') == 'constantTarget' and record['kind'] == 'asyncDirect' and 'target' in record:
            found['jumps'] += 1
    assert sum(found.values()) == total['right'], truth['image']
    return {**found, **{key: total[key] for key in ('wider', 'wrong', 'untied', 'unknown', 'notFound')}}


def score_signed(document: dict, truth: dict) -> tuple:
    """(counts, wrong) of `signed` at the authenticating branches whose signing the truth states."""
    rows = {row['address']: row for row in document['calls']}
    counts, wrong = dict.fromkeys(SIGNED_COLUMNS, 0), []
    for item in truth.get('signing', ()):
        address, said = item['address'], rows.get(item['address'], {}).get('signed')
        if said is None:
            counts['notFound'] += 1
            wrong.append((address, 'no `signed` at an authenticating branch'))
            continue
        differs = [key for key, stated, held in (('key', said['key'], item['key']),
                                                 ('constant', said['constant'], item['constant']),
                                                 ('address', said['address'], item['byAddress']))
                   if stated is not None and stated != held]
        if differs:
            counts['wrong'] += 1
            wrong.append((address, 'signed: ' + ' and '.join(differs)))
        else:
            counts['unknown' if None in (said['constant'], said['address']) else 'right'] += 1
    counts['gap'] = len(truth.get('signingGaps', ()))
    return counts, wrong


def score(document: dict, truth: dict) -> dict:
    name = truth['image']
    names = type_names(name)
    rows = {row['address']: row for row in document['calls']}
    records, twice = {}, []
    for record in truth['records']:  # one branch has one answer: a second record is a fault of the truth
        if record['address'] in records:
            twice.append(record['address'])
        else:
            records[record['address']] = record
    counts = {table: dict.fromkeys(COLUMNS, 0) for table in TABLES}
    wrong = []
    jumps = set(truth.get('jumpTables', ()))
    for address, row in rows.items():
        # A row at a jump table: the truth names the branch and states no targets.
        if row['state'] == 'jumpTable':
            found = address in jumps
            counts['jumpTable']['right' if found else 'wrong'] += 1
            if not found:
                wrong.append((name, address, 'jumpTable at a branch that is none'))
        elif address in jumps:
            if row.get('tailCall') or row['state'] in ('proven', 'indicated'):
                counts['jumpTable']['wrong'] += 1
                wrong.append((name, address, 'tail call or slot call at a jump table'))
            else:
                counts['jumpTable']['unknown'] += 1
    for address in jumps - set(rows):
        counts['jumpTable']['notFound'] += 1
    for address, record in records.items():
        row = rows.get(address)
        table = KINDS.get(record.get('table')) if record.get('throughSlot') else 'noSlot'
        if row is not None and row['state'] == 'indicated':
            # Counted by itself, never as proven.
            found = indicated_faults(row, record)
            counts['indicated']['wrong' if found else 'right'] += 1
            if found:
                wrong.append((name, address, 'indicated: ' + '; '.join(found)))
        elif row is None:
            if table != 'noSlot':
                counts[table]['notFound'] += 1
        elif row['state'] == 'proven':
            found = faults(row, record, names)
            counts[table]['wrong' if found else 'right'] += 1
            if row['closed']:
                counts[table]['closedWrong' if found else 'closedRight'] += 1
            if found:
                wrong.append((name, address, '; '.join(text for _, text in found)))
        elif row['state'] == 'notSlot' and table != 'noSlot':
            counts[table]['wrong'] += 1
            wrong.append((name, address, 'notSlot on a dispatch'))
        elif table != 'noSlot':
            counts[table]['unknown'] += 1
    # §5.3: `stackSize` says that a block is sized by the metadata of the call; only the truth that states it is asked.
    for address, record in records.items():
        if rows.get(address, {}).get('convention', {}).get('stackSize') and record.get('sizedBlock') is False:
            wrong.append((name, address, 'stackSize without a block that is sized from this metadata'))
    for address, row in rows.items():
        if address not in records and address not in jumps:
            if row['state'] == 'proven':
                counts[row['table']]['untied'] += 1
            elif row['state'] == 'indicated':
                counts['indicated']['untied'] += 1
    functions = FUNCTIONS.score_functions(document, truth)
    contexts, faulty = score_contexts(document, truth, functions)
    signed, unsigned = score_signed(document, truth)
    wrong += [(name, address, text) for address, text in functions['wrong'] + faulty + unsigned]
    return {'image': name, 'counts': counts, 'wrong': wrong, 'twice': twice, 'contexts': contexts, 'signed': signed,
            'functions': function_columns(document, truth, functions, contexts, faulty)}


def setting(name: str) -> str:
    return name.rsplit('-', 1)[1]


def table(names: list, results: dict | None = None) -> str:
    """The score by setting and table kind, as the fixtures' README states it."""
    results = results or {name: score(document_of(name), load_truth(name)) for name in names}
    lines = ['| Setting | Table | Right | Wrong | Unknown | Not found | Closed right | Closed wrong | Untied |',
             '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for wanted in SETTINGS:
        for kind in TABLES:
            total = {column: sum(results[name]['counts'][kind][column] for name in names
                                 if setting(name) == wanted) for column in COLUMNS}
            if any(total.values()):
                lines.append('| %s | %s | %s |' % (wanted, kind, ' | '.join(str(total[c]) for c in COLUMNS)))
    return '\n'.join(lines) + '\n'


def function_table(names: list, results: dict) -> str:
    """The score of the function rows of the closures, passing and restored images, as the fixtures' README states it."""
    lines = ['| Image | %s |' % ' | '.join(FUNCTION_COLUMNS.values()),
             '| --- |%s' % (' ---: |' * len(FUNCTION_COLUMNS))]
    for name in names:
        if name.startswith(('closures-', 'passing-', 'restored-')):
            counts = results[name]['functions']
            lines.append('| %s | %s |' % (name, ' | '.join(str(counts[column]) for column in FUNCTION_COLUMNS)))
    return '\n'.join(lines) + '\n'


def context_table(names: list, results: dict) -> str:
    """The score of the context rows of each image that has any."""
    lines = ['| Image | Right | Wider | Wrong | Untied |', '| --- | ---: | ---: | ---: | ---: |']
    for name in names:
        counts = results[name]['contexts']
        if any(counts.values()):
            lines.append('| %s | %s |' % (name, ' | '.join(str(counts[column]) for column in CONTEXT_COLUMNS)))
    return '\n'.join(lines) + '\n'


def signed_table(names: list, results: dict) -> str:
    """The score of `signed` of each image whose truth states a signing."""
    lines = ['| Image | Right | Wrong | Unknown | Not found | Gap |', '| --- | ---: | ---: | ---: | ---: | ---: |']
    for name in names:
        counts = results[name]['signed']
        if any(counts.values()):
            lines.append('| %s | %s |' % (name, ' | '.join(str(counts[column]) for column in SIGNED_COLUMNS)))
    total = [sum(results[name]['signed'][column] for name in names) for column in SIGNED_COLUMNS]
    lines.append('| all | %s |' % ' | '.join(map(str, total)))
    return '\n'.join(lines) + '\n'


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Score slot call rows against the compiler.')
    parser.add_argument('images', nargs='*', help='image names; all of them by default')
    parser.add_argument('--verbose', action='store_true')
    options = parser.parse_args(argv)
    names = options.images or image_names()
    results = {name: score(document_of(name), load_truth(name)) for name in names}
    print(table(names, results), end='')
    print('\nFunction rows\n\n' + function_table(names, results), end='')
    print('\nContext rows\n\n' + context_table(names, results), end='')
    print('\nSigned\n\n' + signed_table(names, results), end='')
    bad = [entry for name in names for entry in results[name]['wrong']]
    for entry in bad:
        print('WRONG', *entry)
    for name in names:
        if results[name]['twice']:
            print('TRUTH', name, 'lists these addresses twice:', ' '.join(results[name]['twice']))
    if options.verbose:
        for name in names:
            reasons = document_of(name)['counts']
            print(name, reasons['sites'], reasons['reason'])
    return 1 if bad or any(results[name]['twice'] for name in names) else 0


if __name__ == '__main__':
    sys.exit(main())
