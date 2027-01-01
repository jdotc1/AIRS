#!/usr/bin/env python3
"""Census of what one slot calls document does not say from the file alone.

It reads an `airs.swift-slot-calls` document (docs/swift/SWIFT_SLOT_CALLS_CONTRACT.md §8) and
groups every row without an answer, and every row with only a `likely`, by what the row states.
A row has no answer when its state is `unknown` and it has no `likely`, or a `likely` whose state
is `unknown` too. Every such row is in exactly one group, and so is a row whose state or reason
this script does not know. The groups are checked against the counts of the document, and the
script fails when they do not agree. Only the standard library is used.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

KIND = 'airs.swift-slot-calls'
STATES = ('proven', 'convention', 'function', 'indicated', 'notSlot', 'jumpTable', 'unknown')
REASONS = ('accessorResume', 'asyncReturn', 'constantTarget', 'discriminatorDisagrees', 'importPointer',
           'noSlot', 'noTable', 'otherEntry', 'pointersNotRead', 'receiverNotProven', 'recordDisagrees',
           'tableExtent', 'untracked', 'untypedTable')

# One sentence for what a row states. A key is a reason, then `refusal.by` and its condition, or,
# for `untypedTable`, where its `loads` say that the table pointer came from.
MEANINGS = {
    'otherEntry': 'The function can be entered at a place that its branches do not show, so none of its calls is read.',
    'tableExtent': 'A switch over all cases: the image says where its table of jumps starts, not where it ends.',
    'receiverNotProven': 'The table is that of `x20`, and the function is not proven to get an object there.',
    'noSlot': 'The table of the type has no function at this offset.',
    'recordDisagrees': 'The call and the slot disagree on whether the slot holds a record.',
    'discriminatorDisagrees': 'The call authenticates with another discriminator than the slot is signed with.',
    'pointersNotRead': 'The pointers of the image were not read, so the call was not looked at.',
    'untracked targetUnknown': 'Nothing is known of what the target register holds.',
    'untracked noSibling': 'The target is a word of memory or of the stack that is not followed, and `x20` does '
                           'not hold the word beside it.',
    'noTable noSibling': 'The target is a loaded word or an argument of no table, and `x20` does not hold the word '
                         'beside it.',
    'untracked noRule': 'No rule says what a target of this kind can be.',
    'noTable noRule': 'The target is from no table, and no rule reads a value of its kind.',
    'untracked contextNotSet': 'The target and `x20` were loaded side by side from memory where the function may keep '
                               'unrelated values, and `x20` is also used otherwise.',
    'noTable contextNotSet': 'The target and `x20` stand side by side, but `x20` is also used otherwise, so they '
                             'are not read as a function value.',
    'noTable notInternal 1': 'The target is an argument, and the function is declared or its address is taken, so '
                             'not every caller can be seen.',
    'noTable notInternal 2': 'The target is an argument, and the function can be entered from outside the image.',
    'noTable notInternal 3': 'The target is an argument, and a word of the data leads to the function, so not '
                             'every caller can be seen.',
    'noTable notInternal 4': 'The target is an argument, and the pointers of the image were not all read.',
    'noTable notInternal 5': 'The target is an argument, and the function has no direct call, or one from code '
                             'that cannot be followed.',
    'noTable callerUnknown': 'The target is an argument, and a caller passes something that is not known.',
    'noTable resultUnknown': 'The target is the result of a call, and what that call returns is not known.',
    'noTable candidateUnknown': 'The set of functions that the target can be is not known.',
    'untypedTable record': 'An asynchronous call through a record of a table whose kind nothing states.',
    'untypedTable slotOnly': 'The row lists no load that gave the table pointer, and the image states no type '
                             'for it.',
    'untypedTable 0': 'The table pointer is the first word of a value, as in a class method call, and nothing '
                      'states the type.',
    'untypedTable -8': 'The table pointer is the word in front of something that is not proven to be metadata.',
    'untypedTable positive': 'The table pointer was read at a positive offset of something whose type is not '
                             'known.',
    'untypedTable negative': 'The table pointer was read at a negative offset other than -8, and nothing states '
                             'its type.',
}
ASSUMPTIONS = {
    'calleeKeepsFrame': 'No function on the way of an earlier call writes the frame of its caller or replaces a '
                        'saved register unseen.',
    'calleeKeepsSpills': 'As `calleeKeepsFrame`, and a call leaves every value table saved in the frame that it '
                         'is not handed.',
    'storesKeepSpills': 'As `calleeKeepsSpills`, and a store to an address not known to be in the frame writes no '
                        'saved value table.',
    'brIsTailCall': 'A jump taken after the function gave its frame back leaves the function.',
    'contextKeepsTables': 'A value table kept in the async context is changed only by stores of the function at '
                          'known places.',
}


class CensusError(Exception):
    """The document is not one of slot calls, or the groups do not add up to its counts."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise CensusError(message)


def blocked_by(row: dict) -> str:
    """What a row itself states about why it has no answer."""
    words = [str(row.get('reason'))]
    refusal = row.get('refusal') or {}
    words += [str(refusal[key]) for key in ('by', 'condition') if key in refusal]
    return ' '.join(words)


def open_group(row: dict) -> tuple[str, str]:
    state, reason = row.get('state'), row.get('reason')
    if state not in STATES:
        return f'state `{state}`', 'This census does not know this state.'
    if reason is None:
        return f'`{state}` without a reason', 'The row states no reason.'
    if reason not in REASONS:
        return f'reason `{reason}`', 'This census does not know this reason.'
    refusal, record = row.get('refusal') or {}, 'record' in row
    words, key = [f'`{reason}`'], [reason]
    if reason == 'untypedTable':
        loads = row.get('loads', [])
        offset = loads[-2].get('offset') if len(loads) > 1 else None
        if record:
            shape, label = 'record', 'through a record'
        elif offset is None:
            shape, label = 'slotOnly', 'slot load only'
        elif offset in (0, -8):
            shape, label = str(offset), f'table at {offset}'
        else:
            shape = 'positive' if offset > 0 else 'negative'
            label = f'table at a {shape} offset'
        words.append(label)
        key.append(shape)
    else:
        if 'by' in refusal:
            condition = refusal.get('condition')
            words.append(f'`{refusal["by"]}`' + (f' {condition}' if condition is not None else ''))
            key.append(str(refusal['by']))
            if condition is not None:
                key.append(str(condition))
        if record:
            words.append('record')
    name = ', '.join(words)
    meaning = MEANINGS.get(' '.join(key), 'This census has no sentence for this case.')
    if 'likely' in row:
        assumption = row['likely'].get('assumption')
        name += f'; `{assumption}` gives no answer'
        meaning += f' Still so under `{assumption}`.'
    return name, meaning


def likely_group(row: dict) -> tuple[str, str]:
    assumption = row['likely'].get('assumption')
    return f'`{assumption}`', ASSUMPTIONS.get(assumption, 'This census does not know this assumption.')


def grouped(rows: list[tuple[str, str, dict]]) -> list[dict]:
    members: dict[str, list[dict]] = {}
    meanings = {}
    for name, meaning, row in rows:
        members.setdefault(name, []).append(row)
        meanings[name] = meaning
    groups = [{'group': name, 'meaning': meanings[name], 'rows': len(found),
               'functions': len({row.get('function') for row in found}),
               'example': min((row['address'] for row in found), key=lambda address: int(address, 16)),
               'blockedBy': dict(sorted(Counter(blocked_by(row) for row in found).items()))}
              for name, found in members.items()]
    for group in groups:
        given = Counter(str(row['likely'].get('state')) for row in members[group['group']] if 'likely' in row)
        if given:
            group['likelyStates'] = dict(sorted(given.items(), key=lambda item: (-item[1], item[0])))
    return sorted(groups, key=lambda group: (-group['rows'], group['group']))


def total(rows: list[tuple[str, str, dict]]) -> dict:
    return {'rows': len(rows), 'functions': len({row.get('function') for _, _, row in rows})}


def census(document: dict) -> dict:
    require(isinstance(document, dict) and document.get('kind') == KIND,
            f'Not a document of kind {KIND}')
    calls, counts = document['calls'], document['counts']
    opened, likely, outside = [], [], 0
    for row in calls:
        known = row.get('state') in STATES and (row.get('reason') is None or row.get('reason') in REASONS)
        if known and row['state'] != 'unknown':
            continue
        outside += row.get('state') != 'unknown'
        if known and 'likely' in row and row['likely'].get('state') != 'unknown':
            likely.append((*likely_group(row), row))
        else:
            opened.append((*open_group(row), row))

    states = Counter(str(row.get('state')) for row in calls)
    proven = [row for row in calls if row.get('state') == 'proven']
    convention = Counter('convention' if 'convention' in row else str(row.get('conventionReason', 'neither'))
                         for row in proven)
    openness = Counter('closed' if row.get('closed') else str(row.get('openReason', 'noReason'))
                       for row in proven)
    result = {
        'model': document.get('model'),
        'architecture': document.get('image', {}).get('architecture'),
        'sha256': document.get('image', {}).get('sha256'),
        'sites': len(calls),
        'states': dict(sorted(states.items(), key=lambda item: (-item[1], item[0]))),
        'proven': {'convention': dict(sorted(convention.items(), key=lambda item: (-item[1], item[0]))),
                   'openReason': dict(sorted(openness.items(), key=lambda item: (-item[1], item[0])))},
        'open': grouped(opened),
        'likely': grouped(likely),
        'totals': {'open': total(opened), 'likely': total(likely)},
    }

    require(len(calls) == counts.get('sites'), 'The rows are not as many as counts.sites')
    require(len({row.get('address') for row in calls}) == len(calls), 'Two rows have one address')
    require(dict(states) == counts.get('state', {}), 'The states of the rows disagree with counts.state')
    reasons = Counter(row['reason'] for row in calls if 'reason' in row)
    require(dict(reasons) == counts.get('reason', {}), 'The reasons of the rows disagree with counts.reason')
    closed = sum(bool(row.get('closed')) for row in proven)
    require((closed, len(proven) - closed) == (counts.get('closed', 0), counts.get('open', 0)),
            'The proven rows disagree with counts.closed and counts.open')
    placed = sum(group['rows'] for group in result['open'] + result['likely'])
    require(placed == counts.get('state', {}).get('unknown', 0) + outside,
            'The groups do not add up to the rows without a proof')
    with_likely = sum('likely' in row for _, _, row in opened + likely)
    require(with_likely == counts.get('likely', 0) == sum('likely' in row for row in calls),
            'The groups do not hold the rows that counts.likely counts')
    return result


def markdown(result: dict) -> str:
    def table(head: list[str], rows: list[list], right: tuple[int, ...] = ()) -> list[str]:
        rule = ['---:' if index in right else '---' for index in range(len(head))]
        return ['| ' + ' | '.join(str(cell) for cell in row) + ' |' for row in [head, rule, *rows]] + ['']

    lines = [f'Model `{result["model"]}`, {result["architecture"]}, image SHA-256 `{result["sha256"]}`, '
             f'{result["sites"]:,} sites.', '', '## All states', '']
    lines += table(['State', 'Rows'], [[f'`{name}`', f'{rows:,}'] for name, rows in result['states'].items()], (1,))
    for title, key in (('`proven` by convention', 'convention'), ('`proven` by openness', 'openReason')):
        lines += table([title, 'Rows'],
                       [[f'`{name}`', f'{rows:,}'] for name, rows in result['proven'][key].items()], (1,))
    for title, key in (('Rows without an answer', 'open'), ('Rows with only a `likely`', 'likely')):
        given = ['The `likely` says'] if key == 'likely' else []
        rows = []
        for group in [*result[key], {'group': 'All', 'meaning': '', **result['totals'][key], 'example': ''}]:
            states = ', '.join(f'{count:,} `{name}`' for name, count in group.get('likelyStates', {}).items())
            rows.append([group['group'], group['meaning'], *([states] if given else []), f'{group["rows"]:,}',
                         f'{group["functions"]:,}', f'`{group["example"]}`' if group['example'] else ''])
        lines += [f'## {title}', '']
        lines += table(['Group', 'What it means', *given, 'Rows', 'Functions', 'Example'], rows,
                       (2 + len(given), 3 + len(given)))
    return '\n'.join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('document', type=Path, help='A slot calls document (JSON)')
    parser.add_argument('--format', choices=('markdown', 'json'), default='markdown')
    parser.add_argument('--output', type=Path, help='File to write; standard output without it')
    args = parser.parse_args(argv)
    try:
        result = census(json.loads(args.document.read_text(encoding='utf-8')))
    except (OSError, ValueError, KeyError, CensusError) as error:
        print(f'swift_slot_calls_census: {error}', file=sys.stderr)
        return 1
    text = json.dumps(result, indent=2) + '\n' if args.format == 'json' else markdown(result)
    if args.output:
        args.output.write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
