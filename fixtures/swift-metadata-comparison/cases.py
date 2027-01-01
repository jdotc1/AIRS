#!/usr/bin/env python3
"""Write cases.json: hand-made pairs of metadata documents and what the comparison contract calls for.

Each expected value below is written out from docs/swift/SWIFT_METADATA_COMPARISON_CONTRACT.md. The helpers
only fill in the parts of an input document that a reader would have written; nothing here compares two
documents. Run with no arguments; cases.json is written beside this file.
"""
import copy
import json
import os

CASES = []


def canonical(value) -> bytes:
    """Reader contract §12.1."""
    return (json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')


# ---------------------------------------------------------------------------- input documents

IMAGE = {'architecture': 'arm64', 'bytes': 65536, 'fileType': 'dylib', 'imageBase': '0x0',
         'pointers': {'encoding': 'none'}, 'sha256': '11' * 32}
SECTIONS = ('__swift5_types', '__swift5_types2', '__swift5_protos', '__swift5_proto', '__swift5_fieldmd',
            '__swift5_assocty', '__swift5_builtin')


def ref(text=None, declined=None, mangled='x'):
    """A typeRef: read, with a text, or declined, with a reason."""
    out = {'mangled': mangled}
    if text is not None:
        out['text'] = text
    if declined is not None:
        out['declined'] = declined
    return out


def F(name, text=None, var=False, indirect=False, artificial=False, declined=None, typ=None):
    """A field or case. name None: no name stored. text None and typ None: no type."""
    out = {}
    if name is not None:
        out['name'] = name
    if typ is not None:
        out['type'] = typ
    elif text is not None:
        out['type'] = ref(text)
    for key, value in (('mutable', var), ('indirect', indirect), ('artificial', artificial)):
        if value:
            out[key] = True
    if declined:
        out['declined'] = declined
    return out


def T(name, fields=(), kind='struct', meta='read', **extra):
    out = {'kind': kind, 'name': name, 'section': '__swift5_types', 'fieldMetadata': meta,
           'flags': {'struct': 81, 'class': 80, 'enum': 82}[kind]}
    if fields:
        out['fields'] = list(fields)
    if kind == 'enum':
        payload = sum(1 for field in fields if 'type' in field)
        out['payloadCases'] = payload
        out['emptyCases'] = len(fields) - payload
    else:
        out['fieldOffsetVector'] = 2
    out.update(extra)
    return out


def E(name, cases=(), **extra):
    return T(name, cases, kind='enum', **extra)


def K(name, fields=(), **extra):
    return T(name, fields, kind='class', **extra)


def PA(name='A', kind='type'):
    out = {'key': True, 'kind': kind}
    if name is not None:
        out['name'] = name
    return out


def Q(text, subject='A', **extra):
    """A conformance requirement of a generic context or signature; text None leaves it out."""
    out = {'key': True, 'kind': 'conformance', 'subject': ref(subject)}
    if text is not None:
        out['text'] = text
    out.update(extra)
    return out


def G(parameters=(), requirements=(), conditional=()):
    out = {}
    if parameters:
        out['parameters'] = list(parameters)
    if requirements:
        out['requirements'] = list(requirements)
    if conditional:
        out['conditionalProtocols'] = list(conditional)
    return out


def R(kind, **extra):
    """A protocol requirement; its index is filled in by P."""
    return dict({'kind': kind}, **extra)


def P(name, requirements=(), signature=(), associated=(), **extra):
    out = {'name': name, 'flags': 65603}
    if requirements:
        out['requirements'] = [dict(entry, index=i) for i, entry in enumerate(requirements)]
    if signature:
        out['requirementSignature'] = list(signature)
    if associated:
        out['associatedTypes'] = list(associated)
    out.update(extra)
    return out


def NR(name=None, kind='struct', address='0x100', **extra):
    """A reference record."""
    out = {'address': address, 'form': 'direct', 'kind': kind}
    if name is not None:
        out['name'] = name
    out.update(extra)
    return out


def C(type_, protocol, **extra):
    """A conformance; a string is the name of the reference."""
    if isinstance(type_, str):
        type_ = NR(type_)
    if isinstance(protocol, str):
        protocol = NR(protocol, kind='protocol', address='0x200')
    out = {'type': type_, 'protocol': protocol, 'flags': 0}
    out.update(extra)
    return out


def W(name, type_=None):
    out = {'type': ref(type_) if isinstance(type_, str) else type_}
    if name is not None:
        out['name'] = name
    return out


def A(conforming, protocol, *entries):
    return {'conforming': ref(conforming) if isinstance(conforming, str) else conforming,
            'protocol': ref(protocol) if isinstance(protocol, str) else protocol,
            'types': list(entries)}


def L(text, size=8, alignment=8, stride=8, extra_inhabitants=0, takable=True, typ=None):
    out = {'type': typ if typ is not None else ref(text), 'size': size, 'alignment': alignment,
           'stride': stride, 'extraInhabitants': extra_inhabitants}
    if takable:
        out['bitwiseTakable'] = True
    return out


def U(type_text, fields=()):
    out = {'kind': 'struct', 'type': ref(type_text)}
    if fields:
        out['fields'] = list(fields)
    return out


def type_refs(d):
    """Every typeRef of a document, once for each time it is written."""
    def of_requirements(entries):
        for entry in entries:
            for key in ('subject', 'type'):
                if key in entry:
                    yield entry[key]

    def of_fields(entry):
        for field in entry.get('fields', ()):
            if 'type' in field:
                yield field['type']

    for t in d['types']:
        yield from of_requirements(t.get('generic', {}).get('requirements', ()))
        if 'superclass' in t:
            yield t['superclass']
        yield from of_fields(t)
    for p in d['protocols']:
        yield from of_requirements(p.get('requirementSignature', ()))
        for entry in p.get('requirements', ()):
            if 'defaultType' in entry:
                yield entry['defaultType']
    for c in d['conformances']:
        yield from of_requirements(c.get('conditions', ()))
        if 'globalActor' in c:
            yield c['globalActor']
    for a in d['associatedTypes']:
        yield a['conforming']
        yield a['protocol']
        for entry in a['types']:
            yield entry['type']
    for layout in d['builtinLayouts']:
        yield layout['type']
    for u in d['unattachedFields']:
        yield u['type']
        if 'superclass' in u:
            yield u['superclass']
        yield from of_fields(u)


def doc(types=(), protocols=(), conformances=(), associated=(), layouts=(), unattached=(), fieldmd=True,
        lost=None, uninterpreted=(), image=None):
    """A document with right counts. `lost` maps a section name to its declined records."""
    d = {'kind': 'airs.swift-metadata', 'schemaVersion': 1, 'model': 'swift-runtime-metadata-v1',
         'pointerModel': 'swift-metadata-pointer-v1', 'image': copy.deepcopy(image or IMAGE),
         'uninterpretedSections': sorted(uninterpreted, key=lambda s: s.encode())}
    for key, entries, base in (('types', types, 0x1000), ('protocols', protocols, 0x2000),
                               ('conformances', conformances, 0x3000), ('associatedTypes', associated, 0x4000),
                               ('builtinLayouts', layouts, 0x5000), ('unattachedFields', unattached, 0x6000)):
        d[key] = []
        for i, entry in enumerate(entries):
            entry = copy.deepcopy(entry)
            entry.setdefault('address', '0x%x' % (base + 16 * i))
            d[key].append(entry)
    lost = lost or {}
    d['sections'] = []
    for number, name in enumerate(SECTIONS):
        if name in ('__swift5_types', '__swift5_types2'):
            read = sum(1 for t in d['types'] if t['section'] == name)
        elif name == '__swift5_fieldmd':
            read = sum(1 for t in d['types'] if t['fieldMetadata'] == 'read') + len(d['unattachedFields'])
        else:
            key = {'__swift5_protos': 'protocols', '__swift5_proto': 'conformances',
                   '__swift5_assocty': 'associatedTypes', '__swift5_builtin': 'builtinLayouts'}[name]
            read = len(d[key])
        declined = lost.get(name, {})
        records = read + sum(declined.values())
        if name == '__swift5_fieldmd':
            if not fieldmd:
                assert not read
                continue
        elif not records:
            continue
        section = {'name': name, 'address': '0x%x' % (0x8000 + 0x100 * number), 'bytes': 4 * records,
                   'records': records, 'read': read}
        if declined:
            section['declined'] = dict(declined)
        d['sections'].append(section)
    found = list(type_refs(d))
    counts = {'total': len(found), 'read': sum(1 for r in found if 'declined' not in r)}
    declined = {}
    for r in found:
        if 'declined' in r:
            declined[r['declined']] = declined.get(r['declined'], 0) + 1
    if declined:
        counts['declined'] = declined
    d['typeReferences'] = counts
    return d


def patched(d, change):
    """A copy of a document, changed in one place."""
    d = copy.deepcopy(d)
    change(d)
    return d


def raw(data) -> dict:
    """The exact bytes of an input, as a Latin-1 string."""
    if isinstance(data, str):
        data = data.encode('latin-1')
    return {'text': data.decode('latin-1')}


def edited(d, old, new) -> dict:
    """The canonical bytes of a document with one piece of text replaced."""
    data = canonical(d).decode('ascii')
    assert old in data, (old, data)
    return raw(data.replace(old, new, 1))


# ---------------------------------------------------------------------------- expected values

ITEMS = ['type', 'protocol', 'conformance', 'associatedType', 'layout']
WITHOUT_FIELDMD = ['type', 'protocol', 'conformance']


def complete_without(*items):
    return [item for item in ITEMS if item not in items]


def tot(item, before, after, **counts):
    out = dict.fromkeys(('unchanged', 'changed', 'notCompared', 'added', 'removed', 'unobservedBefore',
                         'unobservedAfter', 'ambiguousBefore', 'ambiguousAfter', 'unkeyedBefore',
                         'unkeyedAfter'), 0)
    assert set(counts) <= set(out)
    out.update(counts, before=before, after=after)
    return ['/totals/' + item, out]


def row(item, key, disposition, before=1, after=1, changes=(), gaps=(), fields=()):
    out = {'item': item, 'key': list(key), 'disposition': disposition, 'before': before, 'after': after}
    for name, entries in (('changes', changes), ('gaps', gaps), ('fields', fields)):
        if entries:
            out[name] = list(entries)
    return out


def tr(name, disposition, before=1, after=1, **parts):
    return row('type', [name], disposition, before, after, **parts)


def pr(name, disposition, before=1, after=1, **parts):
    return row('protocol', [name], disposition, before, after, **parts)


def cr(type_, protocol, disposition, before=1, after=1, **parts):
    return row('conformance', [type_, protocol], disposition, before, after, **parts)


def ar(conforming, protocol, name, disposition, before=1, after=1, **parts):
    return row('associatedType', [conforming, protocol, name], disposition, before, after, **parts)


def lr(text, disposition, before=1, after=1, **parts):
    return row('layout', [text], disposition, before, after, **parts)


def sides(facet, before, after):
    out = {'facet': facet}
    if before is not None:
        out['before'] = before
    if after is not None:
        out['after'] = after
    return out


def ch(facet, before=None, after=None):
    """A change; None stands for the value none and is left out, False is written."""
    return sides(facet, before, after)


def gp(facet, before=None, after=None):
    """A gap; None stands for a side that has a value."""
    return sides(facet, before, after)


def fe(name, disposition, before=None, after=None, gapBefore=None, gapAfter=None):
    out = {'name': name, 'disposition': disposition}
    for key, value in (('before', before), ('after', after), ('gapBefore', gapBefore), ('gapAfter', gapAfter)):
        if value is not None:
            out[key] = value
    return out


def rows(*entries):
    return ['/rows', list(entries)]


def complete(side, items):
    return ['/%s/complete' % side, items]


def case(name, rule, why, before, after, *values, refusal=None):
    entry = {'name': name, 'rule': rule, 'why': why, 'before': before, 'after': after}
    assert bool(values) != bool(refusal), name
    if refusal:
        entry['refusal'] = refusal
    else:
        entry['values'] = list(values)
    CASES.append(entry)


def same(name, rule, why, document, *values):
    case(name, rule, why, document, document, *values)


ITEM_OF = {'types': 'type', 'protocols': 'protocol', 'conformances': 'conformance', 'associated': 'associatedType',
           'layouts': 'layout'}
KEY_AFTER = {'conformance': ['M.P'], 'associatedType': ['M.P', 'E']}
GATHERED = None


def keyed(name, rule, why, argument, key, before, after, disposition=None, **parts):
    """The items of one key. `before` and `after` take the key and give the entries of a side;
    disposition None: unchanged, no row. While gathering, the key is the next number."""
    if GATHERED is not None:
        GATHERED.append((name, why, argument, before, after, disposition, parts))
        return
    emit(name, rule, why, argument, [(key, before, after, disposition, parts)])


def emit(name, rule, why, argument, group):
    item = ITEM_OF[argument]
    sides_of = [[], []]
    expected = []
    counts = {}

    def count(word, number):
        counts[word] = counts.get(word, 0) + number

    total_before = total_after = 0
    for key, before, after, disposition, parts in group:
        one, two = before(key), after(key)
        sides_of[0] += one
        sides_of[1] += two
        b = sum(len(e['types']) for e in one) if argument == 'associated' else len(one)
        a = sum(len(e['types']) for e in two) if argument == 'associated' else len(two)
        total_before += b
        total_after += a
        if disposition is None:
            assert a == b
            count('unchanged', b)
            continue
        expected.append(row(item, [key] + KEY_AFTER.get(item, []), disposition, b, a, **parts))
        if disposition == 'ambiguous':
            count('ambiguousBefore', b)
            count('ambiguousAfter', a)
        elif disposition in ('added', 'removed'):
            count(disposition, a if disposition == 'added' else b)
        else:
            count(disposition, 1)
    case(name, rule, why, doc(**{argument: sides_of[0]}), doc(**{argument: sides_of[1]}), rows(*expected),
         tot(item, total_before, total_after, **counts))


def gather():
    global GATHERED
    assert GATHERED is None
    GATHERED = []


def gathered(name, rule):
    """One case of everything since gather(): the n-th part has the key M.n."""
    global GATHERED
    parts_list, GATHERED = GATHERED, None
    argument = parts_list[0][2]
    assert all(entry[2] == argument for entry in parts_list)
    group = [('M.%02d' % i, before, after, disposition, parts)
             for i, (_, _, _, before, after, disposition, parts) in enumerate(parts_list)]
    why = '; '.join('M.%02d %s: %s' % (i, entry[0], entry[1]) for i, entry in enumerate(parts_list))
    emit(name, rule, why, argument, group)


def renamed(*entries):
    return lambda key: [dict(entry, name=key) for entry in entries]


BASE = T('M.S', [F('x', 'Swift.Int')])
GOOD = doc([BASE])
INVALID, MISMATCH = 'invalidDocument', 'modelMismatch'


def bad(name, why, after, refusal=INVALID, rule='§2 step 4', before=None):
    case(name, rule, why, GOOD if before is None else before, after, refusal=refusal)


# ---------------------------------------------------------------------------- §2 step 2: the form

def step_two():
    def form(name, why, data, refusal=INVALID, before=None):
        bad(name, why, data if isinstance(data, dict) else raw(data), refusal, '§2 step 2', before)

    good = canonical(GOOD)
    text = good.decode('ascii')
    form('form-empty-input', 'no bytes are not one JSON value', b'')
    form('form-truncated', 'an unfinished value', good[:len(good) // 2])
    form('form-no-final-line-feed', 'the final line feed is part of the form', good[:-1])
    form('form-two-line-feeds', 'exactly one final line feed', good + b'\n')
    form('form-space-after-colon', 'no spaces outside strings', edited(GOOD, '"kind":', '"kind": '))
    form('form-byte-order-mark', 'a byte order mark is not written', b'\xef\xbb\xbf' + good)
    form('form-second-value', 'one JSON value, not two', good + good)
    keys = json.loads(text)
    form('form-keys-not-sorted', 'keys are written in byte order',
         json.dumps({k: keys[k] for k in sorted(keys, reverse=True)}, separators=(',', ':')) + '\n')
    accent = doc([T('M.\u00e9')])
    slash = doc([T('M.a/b')])
    form('form-escaped-printable', 'a printable character is written as itself', edited(GOOD, 'M.S', 'M\\u002eS'))
    form('form-upper-case-hex', 'escapes have lower-case digits', edited(accent, '\\u00e9', '\\u00E9'))
    form('form-raw-utf8', 'characters above U+007E are escaped', edited(accent, '\\u00e9', '\xc3\xa9'))
    form('form-escaped-slash', 'the slash is not escaped', edited(slash, 'a/b', 'a\\/b'))
    form('form-long-escape-of-line-feed', 'a line feed is written \\n', edited(doc([T('M.\n')]), '\\n', '\\u000a'))
    form('form-raw-tab-in-string', 'a control character is never raw', edited(GOOD, 'M.S', 'M.\tS'))
    form('form-lone-surrogate', 'half of a surrogate pair is no character and has no UTF-8 bytes',
         edited(GOOD, 'M.S', 'M.\\ud800'))
    for name, why, old, new in (
            ('float', 'only integers', '"schemaVersion":1', '"schemaVersion":1.0'),
            ('negative', 'no number below 0', '"bytes":65536', '"bytes":-1'),
            ('leading-zero', 'no leading zero', '"bytes":65536', '"bytes":065536')):
        form('form-number-' + name, why, edited(GOOD, old, new))
    zero = doc(layouts=[L('M.S')])
    form('form-number-minus-zero', 'no sign, also on 0',
         edited(zero, '"extraInhabitants":0', '"extraInhabitants":-0'))
    form('form-largest-integer', '2^64 - 1 is a number of the form, so the list reaches step 3',
         '[18446744073709551615]\n', MISMATCH)
    form('form-integer-2-to-64', '2^64 is above the range', '[18446744073709551616]\n')
    form('form-integer-5000-digits', 'a number too long for some converters is still a refusal',
         '[' + '9' * 5000 + ']\n')
    form('form-null', 'no null, whatever else is true of the value', '[null]\n')
    form('form-null-in-document', 'no null in a document', edited(GOOD, '"uninterpretedSections":[]',
                                                                   '"uninterpretedSections":null'))
    form('form-duplicate-key-in-document', 'no object has a key twice, also with equal values',
         edited(GOOD, '"schemaVersion":1', '"schemaVersion":1,"schemaVersion":1'))
    form('form-key-twice', 'no object has a key twice', '{"a":1,"a":1}\n')
    form('form-key-twice-not-ascii', 'no object has a key twice, also a key above U+007E',
         '{"\\u00e9":1,"\\u00e9":2}\n')
    form('form-keys-out-of-order', 'keys are written in byte order, in any object', '[{"b":1,"a":2}]\n')
    form('form-equivalent-keys', 'two spellings of one character are two keys, so the object reaches step 3',
         '{"e\\u0301":2,"\\u00e9":1}\n', MISMATCH)
    form('form-equivalent-keys-out-of-order', 'their order is that of their bytes',
         '{"\\u00e9":1,"e\\u0301":2}\n')
    form('form-value-inside-11', 'a number inside 11 lists is allowed and the list reaches step 3',
         '[' * 11 + '1' + ']' * 11 + '\n', MISMATCH)
    form('form-value-inside-12', 'a number inside 12 lists is too deep', '[' * 12 + '1' + ']' * 12 + '\n')
    form('form-objects-inside-12', 'objects count as lists do; keys do not count',
         '{"a":' * 12 + '1' + '}' * 12 + '\n')
    form('form-very-deep', 'hostile nesting is a refusal', '[' * 20000 + ']' * 20000 + '\n')


# ---------------------------------------------------------------------------- §2 step 3 and the order

def step_three():
    def mm(name, why, data, before=None, refusal=MISMATCH):
        bad(name, why, data, refusal, '§2 step 3', before)

    mm('model-top-is-list', 'not an object', raw('[]\n'))
    mm('model-empty-object', 'none of the four keys', raw('{}\n'))
    for name, key, value in (('kind', 'kind', 'airs.swift-metadata-comparison'), ('schema-2', 'schemaVersion', 2),
                             ('model', 'model', 'swift-runtime-metadata-v3'),
                             ('pointer-model', 'pointerModel', 'swift-metadata-pointer-v2')):
        mm('model-other-' + name, 'another %s' % key,
           patched(GOOD, lambda d: d.__setitem__(key, value)))
    for key in ('schemaVersion', 'pointerModel'):
        mm('model-missing-' + key, 'without ' + key, patched(GOOD, lambda d: d.pop(key)))
    mm('model-schema-is-string', 'the string "1" is not 1', edited(GOOD, '"schemaVersion":1', '"schemaVersion":"1"'))
    mm('model-schema-is-true', 'true is not 1', edited(GOOD, '"schemaVersion":1', '"schemaVersion":true'))
    other = patched(GOOD, lambda d: d.__setitem__('model', 'swift-runtime-metadata-v3'))
    mm('model-checked-before-content', 'step 3 comes before the keys of step 4',
       patched(other, lambda d: d.__setitem__('extra', 1)))
    mm('model-checked-before-counts', 'step 3 comes before the counts of step 4',
       patched(other, lambda d: d['typeReferences'].__setitem__('total', 7)))
    mm('form-checked-before-model', 'step 2 comes before step 3: a space and another model',
       edited(other, '"model":', '"model": '), refusal=INVALID)
    mm('null-checked-before-model', 'step 2 comes before step 3: a null and another kind',
       raw('{"kind":null}\n'), refusal=INVALID)

    wrong = patched(GOOD, lambda d: d['typeReferences'].__setitem__('total', 7))
    spaced = edited(GOOD, '"kind":', '"kind": ')
    for name, why, before, after, code in (
            ('before-model-after-form', 'all steps of the before document come first', other, spaced, MISMATCH),
            ('before-content-after-model', 'step 4 of before comes before step 3 of after', wrong, other, INVALID),
            ('before-content-after-form', 'step 4 of before, then step 2 of after: before is named', wrong,
             raw('[null]\n'), INVALID),
            ('before-form-after-model', 'before fails at step 2', spaced, other, INVALID),
            ('before-model-after-content', 'before fails at step 3', other, wrong, MISMATCH),
            ('before-alone-model', 'the before document is checked', other, GOOD, MISMATCH)):
        case('order-' + name, '§2', why, before, after, refusal=code)


# ---------------------------------------------------------------------------- §2 step 4

def step_four():
    full = doc([T('M.S', [F('x', 'Swift.Int')], module='M')], [P('M.P')], [C('M.S', 'M.P')],
               [A('M.S', 'M.P', W('E', 'Swift.Int'))], [L('M.S')], [U('M.Gone')])

    def broken(name, why, change, base=full):
        bad('document-' + name, why, patched(base, change), before=base)

    broken('unknown-top-key', 'only the keys of M §12.2', lambda d: d.__setitem__('extra', 1))
    broken('unknown-type-key', 'only the keys of M §12.2', lambda d: d['types'][0].__setitem__('size', 8))
    broken('unknown-field-key', 'only the keys of M §12.2',
           lambda d: d['types'][0]['fields'][0].__setitem__('offset', 8))
    for key in ('image', 'builtinLayouts', 'typeReferences'):
        bad('document-missing-' + key, 'a key marked ! is always there',
            patched(doc(), lambda d: d.pop(key)))
    for where, path, key in (
            ('image', lambda d: d['image'], 'sha256'),
            ('pointers', lambda d: d['image']['pointers'], 'encoding'),
            ('section', lambda d: d['sections'][0], 'address'),
            ('type', lambda d: d['types'][0], 'section'),
            ('protocol', lambda d: d['protocols'][0], 'flags'),
            ('conformance', lambda d: d['conformances'][0], 'flags'),
            ('associated-record', lambda d: d['associatedTypes'][0], 'address'),
            ('layout', lambda d: d['builtinLayouts'][0], 'extraInhabitants'),
            ('unattached', lambda d: d['unattachedFields'][0], 'kind')):
        broken('missing-%s-%s' % (where, key), 'a key marked ! is always there', lambda d: path(d).pop(key))
    for name, why, change in (
            ('types-is-object', 'types is a list', lambda d: d.__setitem__('types', {'a': 1})),
            ('private-is-one', 'private is true or false, not 1', lambda d: d['types'][0].__setitem__('private', 1)),
            ('flags-is-true', 'flags is an integer', lambda d: d['types'][0].__setitem__('flags', True)),
            ('address-is-number', 'an address is a string', lambda d: d['types'][0].__setitem__('address', 4096)),
            ('address-upper-case', 'lower-case digits', lambda d: d['types'][0].__setitem__('address', '0x1A00')),
            ('address-leading-zero', 'no leading zeros', lambda d: d['types'][0].__setitem__('address', '0x01000')),
            ('address-65-bits', 'an address fits 64 bits',
             lambda d: d['types'][0].__setitem__('address', '0x10000000000000000')),
            ('false-written', 'a false value is left out', lambda d: d['types'][0].__setitem__('private', False)),
            ('empty-list-written', 'an empty list is left out', lambda d: d['types'][0].__setitem__('traits', [])),
            ('empty-string-written', 'an empty string is left out', lambda d: d['types'][0].__setitem__('module', '')),
            ('type-kind-protocol', 'the kind of a type is struct, enum or class',
             lambda d: d['types'][0].__setitem__('kind', 'protocol')),
            ('total-of-references', 'typeReferences counts the type references',
             lambda d: d['typeReferences'].__setitem__('total', 99)),
            ('section-twice', 'no section occurs twice', lambda d: d['sections'].append(dict(d['sections'][-1]))),
            ('records-not-sum', 'records is read and the declined counts together',
             lambda d: d['sections'][0].__setitem__('records', 2)),
            ('declined-not-in-sum', 'records is read and the declined counts together',
             lambda d: d['sections'][0].__setitem__('declined', {'contextKind:9': 1}))):
        broken(name, why, change)

    for number, key, section in ((0, 'types', '__swift5_types'), (1, 'protocols', '__swift5_protos'),
                                 (2, 'conformances', '__swift5_proto'), (3, 'associatedTypes', '__swift5_assocty'),
                                 (4, 'builtinLayouts', '__swift5_builtin')):
        def fewer(d, section=section):
            entry = [s for s in d['sections'] if s['name'] == section][0]
            entry['read'] -= 1
            entry['declined'] = {'nullReference': 1}

        def gone(d, section=section):
            d['sections'] = [s for s in d['sections'] if s['name'] != section]

        if key in ('types', 'conformances', 'builtinLayouts'):
            broken('section-read-%s' % key, 'read of the section is the number of entries', fewer)
        if key not in ('protocols', 'associatedTypes'):
            broken('no-section-%s' % key, 'a list with entries has its section', gone)
    broken('no-section-unattached', 'unattachedFields need __swift5_fieldmd',
           lambda d: d.__setitem__('sections', [s for s in d['sections'] if s['name'] != '__swift5_fieldmd']),
           doc(unattached=[U('M.Gone')]))
    broken('type-counted-in-other-section', 'read counts the types whose section it is',
           lambda d: d['types'][0].__setitem__('section', '__swift5_types2'))

    def in_no_list_of_types(d):
        d['types'][0]['section'] = '__swift5_fieldmd'
        for entry in d['sections']:
            if entry['name'] == '__swift5_types':
                entry['read'], entry['records'] = 0, 0

    broken('type-in-no-list-of-types', 'the section of a type is one of the two that list types',
           in_no_list_of_types)

    def field_type(**change):
        def apply(d):
            d['types'][0]['fields'][0]['type'].update(change)
        return apply

    def nothing_known(d):
        # Counted as read, the only count that a reference without a reason could have.
        del d['types'][0]['fields'][0]['type']['text']

    broken('reference-text-and-reason', 'a type reference has either a text or a declined',
           field_type(declined='textLimit'))
    broken('reference-neither-text-nor-reason', 'a type reference has either a text or a declined', nothing_known)

    def other_reason(d):
        d['types'][0]['fields'][0]['type'] = {'declined': 'ä'}
        counts = d['typeReferences']
        counts['read'], counts['declined'] = counts['read'] - 1, {'ä': 1}

    def other_record_reason(d):
        entry = [s for s in d['sections'] if s['name'] == '__swift5_protos'][0]
        entry['records'], entry['declined'] = entry['read'] + 1, {'ä': 1}

    broken('reference-reason-not-ascii', 'the reasons counted in a declined are ASCII', other_reason)
    broken('record-reason-not-ascii', 'the reasons counted in a declined are ASCII', other_record_reason)
    broken('section-name-not-ascii', 'the names in sections are ASCII',
           lambda d: d['sections'].append(dict(d['sections'][-1], name='__ä', records=0, read=0)))

    words = doc([T('M.S', [F('x', 'Swift.Int')], traits=['actor'], generic=G([PA()], [Q('A: M.P')], ['Copyable']),
                   declined=['accessor:unmappedAddress'])],
                [P('M.P', [R('method')], special='error')],
                [C('M.S', 'M.P', traits=['retroactive'], declined=['witnessTable:unmappedAddress'])],
                [A('M.S', 'M.P', W('E', 'Swift.Int'))], [L('M.S')], [U('M.Gone')])
    for name, path, key, value in (
            ('architecture', lambda d: d['image'], 'architecture', 'arm64\u00e9'),
            ('sha256', lambda d: d['image'], 'sha256', '\u00e9'),
            ('encoding', lambda d: d['image']['pointers'], 'encoding', 'non\u00e9'),
            ('type-kind', lambda d: d['types'][0], 'kind', 'struct\u0301'),
            ('type-section', lambda d: d['types'][0], 'section', '__swift5_types\u0301'),
            ('trait', lambda d: d['types'][0], 'traits', ['actor\u0301']),
            ('type-declined', lambda d: d['types'][0], 'declined', ['accessor:\u00e9']),
            ('field-metadata', lambda d: d['types'][0], 'fieldMetadata', 'read\u0301'),
            ('field-declined', lambda d: d['types'][0]['fields'][0], 'declined', '\u00e9'),
            ('parameter-kind', lambda d: d['types'][0]['generic']['parameters'][0], 'kind', 'type\u0301'),
            ('requirement-kind', lambda d: d['types'][0]['generic']['requirements'][0], 'kind', '\u00e9'),
            ('layout', lambda d: d['types'][0]['generic']['requirements'][0], 'layout', 'AnyObject\u0301'),
            ('conditional-protocol', lambda d: d['types'][0]['generic'], 'conditionalProtocols', ['\u00e9']),
            ('reference-form', lambda d: d['conformances'][0]['type'], 'form', 'direct\u0301'),
            ('reference-kind', lambda d: d['conformances'][0]['type'], 'kind', '\u00e9'),
            ('special', lambda d: d['protocols'][0], 'special', 'error\u0301'),
            ('requirement-of-protocol-kind', lambda d: d['protocols'][0]['requirements'][0], 'kind', '\u00e9'),
            ('conformance-trait', lambda d: d['conformances'][0], 'traits', ['\u00e9']),
            ('unattached-kind', lambda d: d['unattachedFields'][0], 'kind', 'struct\u0301')):
        broken('word-not-ascii-' + name, '%s is a word of M and is ASCII' % key,
               lambda d: path(d).__setitem__(key, value), words)
    same('document-names-and-texts-not-ascii', '§2 step 4', 'names and texts from the image may hold any characters',
         doc([T('M.\u00e9', [F('\u00e9', 'Swift.\u00e9')], module='\u00e9')], uninterpreted=['__TEXT,__\u00e9']),
         rows(), tot('type', 1, 1, unchanged=1))

    for key, entries in (('types', [T('M.A'), T('M.B')]), ('protocols', [P('M.P'), P('M.Q')]),
                         ('conformances', [C('M.S', 'M.P'), C('M.S', 'M.Q')])):
        base = doc(**{key: entries})
        if key != 'protocols':
            broken('%s-descending' % key, 'strictly ascending by address', lambda d: d[key].reverse(), base)
        if key == 'conformances':
            continue
        broken('%s-equal-address' % key, 'strictly ascending by address',
               lambda d: d[key][1].__setitem__('address', d[key][0]['address']), base)
    for argument, key, entries in (('associated', 'associatedTypes', [A('M.A', 'M.P'), A('M.B', 'M.P')]),
                                   ('unattached', 'unattachedFields', [U('M.A'), U('M.B')])):
        broken('%s-descending' % key, 'ascending by address', lambda d: d[key].reverse(),
               doc(**{argument: entries}))

    empty = tot('type', 0, 0)
    same('document-equal-address-associated', '§2 step 4', 'associatedTypes are ascending, not strictly',
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int')), dict(A('M.B', 'M.P', W('E', 'Swift.Int')),
                                                                     address='0x4000')]),
         rows(), tot('associatedType', 2, 2, unchanged=2))
    same('document-equal-address-layouts', '§2 step 4', 'builtinLayouts are ascending, not strictly',
         doc(layouts=[L('M.A'), dict(L('M.B'), address='0x5000')]),
         rows(), tot('layout', 2, 2, unchanged=2))
    same('document-equal-address-unattached', '§2 step 4', 'unattachedFields are ascending, not strictly',
         doc(unattached=[U('M.A'), dict(U('M.B'), address='0x6000')]),
         rows(), ['/before/unattachedFields', 2], ['/after/unattachedFields', 2], empty)
    same('document-addresses-ascend-as-numbers', '§2 step 4', '0x9000 is below 0x10000, though not as a string',
         doc([T('M.A', address='0x9000'), T('M.B', address='0x10000')]), rows(),
         tot('type', 2, 2, unchanged=2))
    bad('document-addresses-descend-as-numbers', '0x10000 then 0x9000 descends, though the strings ascend',
        doc([T('M.A', address='0x10000'), T('M.B', address='0x9000')]))
    same('document-address-64-bits', '§2 step 4', 'the largest address fits',
         doc([T('M.S', address='0xffffffffffffffff')]), rows(), tot('type', 1, 1, unchanged=1))

    layout = doc(layouts=[L('M.S', size=7777)])
    typed = doc([T('M.S', flags=7777)])
    for name, why, base, old, new in (
            ('flags-32-bits', 'flags fits 32 bits', typed, ':7777', ':4294967295'),
            ('size-63-bits', 'another integer fits 63 bits', layout, ':7777', ':9223372036854775807')):
        document = edited(base, old, new)
        case('document-largest-' + name, '§2 step 4', why, document, document, rows())
    bad('document-flags-2-to-32', 'flags fits 32 bits', edited(typed, ':7777', ':4294967296'))
    bad('document-unrecognized-flags-2-to-32', 'unrecognizedFlags fits 32 bits',
        doc([T('M.S', unrecognizedFlags=4294967296)]))
    bad('document-size-2-to-63', 'another integer fits 63 bits', edited(layout, ':7777', ':9223372036854775808'))
    bad('document-image-bytes-2-to-63', 'another integer fits 63 bits',
        edited(GOOD, '"bytes":65536', '"bytes":9223372036854775808'))


# ---------------------------------------------------------------------------- §2, §7: what is allowed

def shape_of_result():
    image = {'architecture': 'arm64', 'bytes': 178944, 'fileType': 'dylib', 'imageBase': '0x100000000',
             'minimumOS': '27.0.0', 'platform': 1, 'sdk': '27.3.0', 'sha256': 'ab' * 32, 'swiftABI': 7,
             'swiftLanguage': '6.4', 'uuid': '53309C2B-A345-3755-BB16-0699D0DE0E17',
             'pointers': {'encoding': 'chained', 'formats': [6], 'importCount': 0, 'importsFormat': 1}}
    other = {'architecture': 'arm64e', 'bytes': 4096, 'fileType': 'execute', 'imageBase': '0x0',
             'pointers': {'encoding': 'none'}, 'sha256': '00' * 32}
    before = doc([BASE], unattached=[U('M.Gone')], image=image)
    after = doc([BASE], image=other)
    sections_before = [
        {'address': '0x8000', 'bytes': 4, 'name': '__swift5_types', 'read': 1, 'records': 1},
        {'address': '0x8400', 'bytes': 8, 'name': '__swift5_fieldmd', 'read': 2, 'records': 2}]
    sections_after = [
        {'address': '0x8000', 'bytes': 4, 'name': '__swift5_types', 'read': 1, 'records': 1},
        {'address': '0x8400', 'bytes': 4, 'name': '__swift5_fieldmd', 'read': 1, 'records': 1}]
    case('result-whole-document', '§7', 'every key of the result; image and sections are M\'s, unchanged; '
         'two architectures are allowed and nothing compared depends on the image', before, after,
         ['/kind', 'airs.swift-metadata-comparison'], ['/schemaVersion', 1],
         ['/model', 'swift-metadata-comparison-v1'], ['/metadataModel', 'swift-runtime-metadata-v1'],
         ['/pointerModel', 'swift-metadata-pointer-v1'],
         ['/before', {'image': image, 'sections': sections_before, 'complete': ITEMS, 'unattachedFields': 1}],
         ['/after', {'image': other, 'sections': sections_after, 'complete': ITEMS, 'unattachedFields': 0}],
         rows(), tot('type', 1, 1, unchanged=1), tot('protocol', 0, 0), tot('conformance', 0, 0),
         tot('associatedType', 0, 0), tot('layout', 0, 0))
    same('result-two-empty-documents', '§7', 'keys marked ! are written when the list is empty and a count is 0',
         doc(fieldmd=False), rows(), ['/before/sections', []], ['/before/unattachedFields', 0],
         complete('before', WITHOUT_FIELDMD), complete('after', WITHOUT_FIELDMD), tot('type', 0, 0),
         tot('protocol', 0, 0), tot('conformance', 0, 0), tot('associatedType', 0, 0), tot('layout', 0, 0))

    moved = T('M.S', [F('x', typ=ref('Swift.Int', mangled='_____'))], address='0x7000', accessor='0x10',
              fieldOffsetVector=9, flags=4177, module='Other', section='__swift5_types2',
              traits=['singletonMetadataPointer'])
    plain = T('M.S', [F('x', 'Swift.Int')], accessor='0x20', module='M')
    case('not-compared-type-details', '§1', 'address, flags word, accessor, field offsets, module, section, '
         'mangled bytes and the other traits are not compared', doc([plain]), doc([moved]),
         rows(), tot('type', 1, 1, unchanged=1))
    case('not-compared-conformance-details', '§1', 'witness table, flags word, forms, addresses and symbols of '
         'the references are not compared',
         doc(conformances=[C('M.S', 'M.P', witnessTable='0x10', flags=196608,
                             traits=['genericWitnessTable', 'resilientWitnesses'])]),
         doc(conformances=[C(NR('M.S', kind='class', address='0x900', symbol='$s1M1SCMn'),
                             NR('M.P', kind='protocol', form='indirect'), address='0x7000',
                             traits=['synthesizedNonunique'])]),
         rows(), tot('conformance', 1, 1, unchanged=1))
    case('not-compared-default-address', '§1', 'the address of a default implementation is not compared, nor '
         'the module and address of a protocol',
         doc(protocols=[P('M.P', [R('method', instance=True, default='0x10')], module='M')]),
         doc(protocols=[P('M.P', [R('method', instance=True, default='0x999')], module='N', address='0x7000')]),
         rows(), tot('protocol', 1, 1, unchanged=1))
    case('not-compared-unattached-fields', '§1', 'field records without a type are only counted',
         doc(unattached=[U('M.Gone', [F('a', 'Swift.Int')])]), doc(unattached=[U('M.Else'), U('M.More')]),
         rows(), ['/before/unattachedFields', 1], ['/after/unattachedFields', 2])


# ---------------------------------------------------------------------------- §3: items and completeness

def samples():
    """One entry of each item under two keys: the doc argument, the section and a row maker."""
    return (
        ('type', 'types', '__swift5_types', T('M.A'), T('M.B'),
         lambda which, *a: tr('M.' + which, *a)),
        ('protocol', 'protocols', '__swift5_protos', P('M.A'), P('M.B'),
         lambda which, *a: pr('M.' + which, *a)),
        ('conformance', 'conformances', '__swift5_proto', C('M.A', 'M.P'), C('M.B', 'M.P'),
         lambda which, *a: cr('M.' + which, 'M.P', *a)),
        ('associatedType', 'associated', '__swift5_assocty', A('M.A', 'M.P', W('E', 'Swift.Int')),
         A('M.B', 'M.P', W('E', 'Swift.Int')), lambda which, *a: ar('M.' + which, 'M.P', 'E', *a)),
        ('layout', 'layouts', '__swift5_builtin', L('M.A'), L('M.B'),
         lambda which, *a: lr('M.' + which, *a)))


def presence():
    every = samples()

    def all_items(chosen=(0, 1), lost=False):
        arguments = {argument: [(one, two)[i] for i in chosen] for _, argument, _, one, two, _ in every}
        if lost:
            arguments['lost'] = {section: {'nullReference': 1} for _, _, section, _, _, _ in every}
        return doc(**arguments)

    def each(disposition, before, after, total_before, total_after, **counts):
        return [rows(*[make('B', disposition, before, after) for *_, make in every])] + [
            tot(item, total_before, total_after, unchanged=1, **counts) for item in ITEMS]

    both, lone = all_items(), all_items((0,))
    lost_both, short = all_items(lost=True), all_items((0,), lost=True)
    none = complete_without(*ITEMS)
    case('items-removed', '§3, §4', 'the after lists are complete', both, lone,
         *each('removed', 1, 0, 2, 1, removed=1), complete('after', ITEMS))
    case('items-added', '§3, §4', 'the before lists are complete', lone, both,
         *each('added', 0, 1, 1, 2, added=1), complete('before', ITEMS))
    case('items-unobserved-before-declined', '§3', 'declined records on the side without the key', short, both,
         *each('unobserved', 0, 1, 1, 2, unobservedAfter=1), complete('before', none))
    case('items-removed-though-own-side-declined', '§4', 'only the side without the key has to be complete',
         lost_both, lone, *each('removed', 1, 0, 2, 1, removed=1), complete('before', none),
         complete('after', ITEMS))
    case('items-added-though-own-side-declined', '§4', 'only the side without the key has to be complete',
         lone, lost_both, *each('added', 0, 1, 1, 2, added=1), complete('after', none))
    case('items-removed-no-section', '§3', 'a section the image does not have counts as empty',
         lone, doc(), rows(*[make('A', 'removed', 1, 0) for *_, make in every]),
         *[tot(item, 1, 0, removed=1) for item in ITEMS], complete('after', ITEMS))
    for item, argument, section, one, two, make in every:
        both = doc(**{argument: [one, two]})
        short = doc(**{argument: [one]}, lost={section: {'nullReference': 1}})
        other = doc(**{argument: [one]}, uninterpreted=['__DATA,' + section])
        case(item + '-unobserved-after-declined', '§3', 'a declined record on the side without the key',
             both, short, rows(make('B', 'unobserved', 1, 0)), tot(item, 2, 1, unchanged=1, unobservedBefore=1),
             complete('after', complete_without(item)))
        case(item + '-unobserved-uninterpreted-section', '§3', 'a second section of the name, not read',
             both, other, rows(make('B', 'unobserved', 1, 0)), tot(item, 2, 1, unchanged=1, unobservedBefore=1),
             complete('after', complete_without(item)))

    types = doc([T('M.A'), T('M.B')])
    for name, why, extra, items in (
            ('types2-declined', 'a declined record of __swift5_types2 counts for types',
             {'lost': {'__swift5_types2': {'nullReference': 1}}}, complete_without('type')),
            ('types2-uninterpreted', 'an uninterpreted __swift5_types2 counts for types',
             {'uninterpreted': ['__DATA,__swift5_types2']}, complete_without('type'))):
        case('type-unobserved-' + name, '§3', why, types, doc([T('M.A')], **extra),
             rows(tr('M.B', 'unobserved', 1, 0)), tot('type', 2, 1, unchanged=1, unobservedBefore=1),
             complete('after', items))
    for name, why, extra, items in (
            ('other-section-declined', 'declined protocols do not touch the types',
             {'lost': {'__swift5_protos': {'nullReference': 2}}}, complete_without('protocol')),
            ('fieldmd-declined', '__swift5_fieldmd is in no list of §3',
             {'lost': {'__swift5_fieldmd': {'fieldKind': 1}}}, ITEMS),
            ('unrelated-uninterpreted', 'other sections, and one whose name only begins so, do not count',
             {'uninterpreted': ['__TEXT,__swift5_capture', '__TEXT,__swift5_types_more']}, ITEMS)):
        case('type-removed-' + name, '§3', why, types, doc([T('M.A')], **extra),
             rows(tr('M.B', 'removed', 1, 0)), tot('type', 2, 1, unchanged=1, removed=1),
             complete('after', items))
    case('protocol-removed-conformance-section-uninterpreted', '§3', '__swift5_proto is not __swift5_protos',
         doc(protocols=[P('M.P')]), doc(uninterpreted=['__DATA,__swift5_proto']),
         rows(pr('M.P', 'removed', 1, 0)), tot('protocol', 1, 0, removed=1),
         complete('after', complete_without('conformance')))
    case('conformance-removed-protocol-section-uninterpreted', '§3', '__swift5_protos is not __swift5_proto',
         doc(conformances=[C('M.A', 'M.P')]), doc(uninterpreted=['__DATA,__swift5_protos']),
         rows(cr('M.A', 'M.P', 'removed', 1, 0)), tot('conformance', 1, 0, removed=1),
         complete('after', complete_without('protocol')))
    case('pair-compared-though-incomplete', '§4', 'completeness matters only for a key that one side lacks',
         types, doc([T('M.A'), T('M.B', private=True)], lost={'__swift5_types': {'nullReference': 1}}),
         rows(tr('M.B', 'changed', changes=[ch('private', False, True)])),
         tot('type', 2, 2, unchanged=1, changed=1))

    def absent(name, kind='struct'):
        return T(name, kind=kind, meta='absent')

    named = doc([absent('__C.CGPoint'), T('M.A'), T('M.B')])
    bare = doc([absent('M.A')], fieldmd=False)
    case('no-fieldmd-imported-type-unobserved', '§3', 'without __swift5_fieldmd a __C. type may be missing, '
         'another type may not; the facet fields is a gap for M.A', named, bare,
         rows(tr('M.A', 'notCompared', gaps=[gp('fields', after='absent')]), tr('M.B', 'removed', 1, 0),
              tr('__C.CGPoint', 'unobserved', 1, 0)),
         tot('type', 3, 1, notCompared=1, removed=1, unobservedBefore=1), complete('after', WITHOUT_FIELDMD))
    case('no-fieldmd-imported-type-unobserved-after', '§3', 'the same with the sides exchanged', bare, named,
         rows(tr('M.A', 'notCompared', gaps=[gp('fields', before='absent')]), tr('M.B', 'added', 0, 1),
              tr('__C.CGPoint', 'unobserved', 0, 1)),
         tot('type', 1, 3, notCompared=1, added=1, unobservedAfter=1), complete('before', WITHOUT_FIELDMD))
    for name, key in (('underscore', '__C_Synthesized.related'),):
        case('no-fieldmd-not-imported-' + name, '§3', 'only a key that begins __C. is excepted',
             doc([T(key)]), doc(fieldmd=False), rows(tr(key, 'removed', 1, 0)), tot('type', 1, 0, removed=1),
             complete('after', WITHOUT_FIELDMD))
    case('no-fieldmd-imported-type-with-fieldmd', '§3', 'a side with the section is complete for __C. types',
         doc([absent('__C.CGPoint')]), doc(), rows(tr('__C.CGPoint', 'removed', 1, 0)),
         tot('type', 1, 0, removed=1), complete('after', ITEMS))
    protocol_, conformance_ = samples()[1], samples()[2]
    case('no-fieldmd-protocol-and-conformance-still-removed', '§3', 'the exception does not reach them',
         doc(protocols=[protocol_[3]], conformances=[conformance_[3]]), doc(fieldmd=False),
         rows(protocol_[5]('A', 'removed', 1, 0), conformance_[5]('A', 'removed', 1, 0)),
         tot('protocol', 1, 0, removed=1), tot('conformance', 1, 0, removed=1))
    witness, sized = samples()[3], samples()[4]
    present = doc(associated=[witness[3]], layouts=[sized[3]])
    case('no-fieldmd-witnesses-and-layouts-unobserved', '§3', 'such a side is not complete for them',
         present, doc(fieldmd=False),
         rows(witness[5]('A', 'unobserved', 1, 0), sized[5]('A', 'unobserved', 1, 0)),
         tot('associatedType', 1, 0, unobservedBefore=1), tot('layout', 1, 0, unobservedBefore=1),
         complete('after', WITHOUT_FIELDMD))

    # One module of an image built without reflection metadata, seen by a type that has no field description.
    whole = doc([T('M.Kept'), T('__C.CGPoint'), T('M.Gone')], associated=[witness[3]], layouts=[sized[3]])
    seen = ('a struct', absent('M.Kept')), ('a class', absent('M.Kept', 'class')), (
        'an enum with a payload', T('M.Kept', kind='enum', meta='absent', payloadCases=1, emptyCases=0))
    for noun, kept in seen:
        name = noun.split()[1] if noun.count(' ') == 1 else 'payload-enum'
        lost = doc([kept], fieldmd=True)
        changed = [] if kept['kind'] == 'struct' else [ch('kind', 'struct', kept['kind'])] + (
            [ch('payloadCases', None, 1), ch('emptyCases', None, 0)] if kept['kind'] == 'enum' else [])
        case('part-without-reflection-' + name, '§3', noun + ' without a field description: its module has no '
             'reflection metadata, and what is missing with it is not removed', whole, lost,
             rows(tr('M.Gone', 'removed', 1, 0),
                  tr('M.Kept', 'changed' if changed else 'notCompared', changes=changed,
                     gaps=[gp('fields', after='absent')]),
                  tr('__C.CGPoint', 'unobserved', 1, 0), witness[5]('A', 'unobserved', 1, 0),
                  sized[5]('A', 'unobserved', 1, 0)),
             tot('associatedType', 1, 0, unobservedBefore=1), tot('layout', 1, 0, unobservedBefore=1),
             complete('after', WITHOUT_FIELDMD))
    choice = T('M.Kept', kind='enum', meta='absent', payloadCases=0, emptyCases=2)
    lists = {'associated': [witness[3]], 'layouts': [sized[3]]}
    for name, why, kept in (
            ('objc-enum', 'an enum without a payload has none when it is marked @objc', choice),
            ('declined', 'a field description that was not read is there', T('M.Kept', meta='declined:unmappedAddress')),
            ('imported', 'an imported type says nothing about a module', absent('__C.Kept'))):
        gap = gp('fields', *(2 * [kept['fieldMetadata']]))
        case('whole-reflection-' + name, '§3', why, doc([kept, T('__C.CGPoint')], **lists), doc([kept]),
             rows(*sorted([tr(kept['name'], 'notCompared', gaps=[gap]), tr('__C.CGPoint', 'removed', 1, 0)],
                          key=lambda entry: entry['key']),
                  witness[5]('A', 'removed', 1, 0), sized[5]('A', 'removed', 1, 0)),
             complete('after', ITEMS))
    case('no-fieldmd-witnesses-and-layouts-unobserved-after', '§3', 'the same with the sides exchanged',
         doc(fieldmd=False), present,
         rows(witness[5]('A', 'unobserved', 0, 1), sized[5]('A', 'unobserved', 0, 1)),
         tot('associatedType', 0, 1, unobservedAfter=1), tot('layout', 0, 1, unobservedAfter=1),
         complete('before', WITHOUT_FIELDMD))


def keys():
    nameless = {'declined': 'typeReferenceKind:3'}
    for name, why, entry in (('type', 'the type has no label', C(nameless, 'M.P')),
                             ('protocol', 'the protocol has no label',
                              C('M.B', {'form': 'indirect', 'declined': 'unmappedAddress'}))):
        if name == 'protocol':
            case('unkeyed-conformance-protocol', '§3', why + ': counted, no row',
                 doc(conformances=[entry]), doc(), rows(), tot('conformance', 1, 0, unkeyedBefore=1),
                 complete('before', complete_without('conformance')))
            continue
        lacking = doc(conformances=[C('M.A', 'M.P'), entry])
        case('unkeyed-conformance-' + name, '§3', why + ': counted, no row, and the side is not complete',
             lacking, doc(conformances=[C('M.A', 'M.P')]), rows(),
             tot('conformance', 2, 1, unchanged=1, unkeyedBefore=1),
             complete('before', complete_without('conformance')), complete('after', ITEMS))
        case('unkeyed-conformance-%s-hides-removal' % name, '§3', 'an unkeyed item leaves the side incomplete',
             doc(conformances=[C('M.A', 'M.P'), C('M.Z', 'M.P')]), lacking,
             rows(cr('M.Z', 'M.P', 'unobserved', 1, 0)),
             tot('conformance', 2, 2, unchanged=1, unobservedBefore=1, unkeyedAfter=1))
    same('unkeyed-both-sides', '§3, §7', 'unkeyed items are never matched with each other',
         doc(conformances=[C(nameless, 'M.P')]), rows(),
         tot('conformance', 1, 1, unkeyedBefore=1, unkeyedAfter=1),
         complete('before', complete_without('conformance')))

    def symbolic(symbol):
        return {'form': 'indirect', 'kind': 'protocol', 'symbol': symbol}

    case('label-is-symbol-without-name', '§3', 'a reference without a name is labelled by its symbol',
         doc(conformances=[C('M.A', symbolic('$s1X1PMp'))]),
         doc(conformances=[C('M.A', symbolic('$s1X1QMp'))]),
         rows(cr('M.A', '$s1X1PMp', 'removed', 1, 0), cr('M.A', '$s1X1QMp', 'added', 0, 1)),
         tot('conformance', 1, 1, removed=1, added=1))
    case('label-is-name-not-symbol', '§3', 'a name is the label also when there is a symbol',
         doc(conformances=[C('M.A', NR('X.P', kind='protocol', symbol='$s1X1PMp'))]),
         doc(conformances=[C('M.A', NR('X.P', kind='protocol', symbol='$s1X1PMp_other'))]),
         rows(), tot('conformance', 1, 1, unchanged=1))
    case('label-of-imported-type-symbol', '§3', 'the label of the type can be a symbol too',
         doc(conformances=[C({'form': 'indirect', 'symbol': '$s1X1TMn'}, 'M.P')]), doc(),
         rows(cr('$s1X1TMn', 'M.P', 'removed', 1, 0)), tot('conformance', 1, 0, removed=1))

    entries = (W('E', 'Swift.Int'), W('F', 'Swift.Int'))
    for name, why, record in (
            ('conforming', 'no text of conforming', A(ref(declined='textLimit'), 'M.P', *entries)),
            ('protocol', 'no text of protocol', A('M.A', ref(declined='textLimit'), *entries))):
        case('unkeyed-associated-' + name, '§3', why + ': every entry of the record is unkeyed',
             doc(associated=[record]), doc(), rows(), tot('associatedType', 2, 0, unkeyedBefore=2),
             complete('before', complete_without('associatedType')))
    lame = dict(W(None, 'Swift.Int'), declined='emptyName')
    case('unkeyed-associated-name', '§3', 'an entry without a name; the others of its record are keyed',
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int'), W('F', 'Swift.Int'))]),
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int'), lame)]),
         rows(ar('M.A', 'M.P', 'F', 'unobserved', 1, 0)),
         tot('associatedType', 2, 2, unchanged=1, unobservedBefore=1, unkeyedAfter=1),
         complete('after', complete_without('associatedType')))
    case('associated-record-without-entries', '§3', 'the items are the entries, not the records',
         doc(associated=[A('M.A', 'M.P')]), doc(), rows(), tot('associatedType', 0, 0))
    case('associated-entries-across-records', '§3', 'the same key in one record or two is the same item',
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int'), W('F', 'Swift.String'))]),
         doc(associated=[A('M.A', 'M.P', W('F', 'Swift.String')), A('M.A', 'M.P', W('E', 'Swift.Int'))]),
         rows(), tot('associatedType', 2, 2, unchanged=2))
    case('unkeyed-layout', '§3', 'a layout whose type has no text',
         doc(layouts=[L('M.A'), L(None, typ=ref(declined='textLimit'))]), doc(layouts=[L('M.A')]), rows(),
         tot('layout', 2, 1, unchanged=1, unkeyedBefore=1), complete('before', complete_without('layout')))


# ---------------------------------------------------------------------------- §4: several items with one key

def ambiguity():
    x = T('M.P', [F('x', 'Swift.Int')], private=True)
    y = T('M.P', [F('y', 'Swift.String')], private=True)
    z = T('M.P', [F('z', 'Swift.Bool')], private=True)

    def same_key(name, why, before, after, disposition='ambiguous'):
        keyed(name, '§4', why, 'types', 'M.P', renamed(*before), renamed(*after), disposition)

    gather()
    same_key('other-order', 'equal contents in another order are unchanged', [x, y, z], [z, x, y], None)
    same_key('one-content-more-often', 'the same contents, not each the same number of times', [x, x, y], [x, y, y])
    same_key('one-changed', 'nothing more is said about them', [x, y], [x, z])
    same_key('two-to-one', 'b and a differ and both are above 0', [x, x], [x])
    same_key('one-to-two', 'b = 1 alone does not make a pair', [x], [x, x])
    same_key('removed', 'b = 2 and a = 0 are two removed items', [x, y], [], 'removed')
    same_key('added', 'b = 0 and a = 3 are three added items', [], [x, y, y], 'added')
    same_key('differences-not-compared', 'address, accessor, flags word and module are not in the content',
             [T('M.P', accessor='0x10'), T('M.P', flags=4177)], [T('M.P'), T('M.P', module='M')], None)
    gathered('same-key-counts', '§4')
    gather()
    same_key('kinds-differ', 'the kind is part of the content', [x, x],
             [x, K('M.P', [F('x', 'Swift.Int')], private=True)])
    same_key('field-order', 'the content holds the field texts in stored order',
             [T('M.P', [F('a', 'Swift.Int'), F('b', 'Swift.Int')]), x],
             [T('M.P', [F('b', 'Swift.Int'), F('a', 'Swift.Int')]), x])
    same_key('var-and-let', 'the content holds the field texts', [x, x],
             [x, T('M.P', [F('x', 'Swift.Int', var=True)], private=True)])
    same_key('field-name', 'a renamed field changes the content', [x, x],
             [x, T('M.P', [F('w', 'Swift.Int')], private=True)])
    same_key('list-not-one-string', 'two requirements are not one requirement with their texts joined',
             [x, T('M.P', generic=G([PA()], [Q('A: ~Swift.Copyable, A: ~Swift.Escapable')]))],
             [x, T('M.P', generic=G([PA()], [Q('A: ~Swift.Copyable'), Q('A: ~Swift.Escapable')]))])
    dup = [T('M.P', [F('a', 'Swift.Int'), F('a', 'Swift.Int')]), x]
    same_key('repeated-field-names', 'repeated field names are no gap', dup, dup, None)
    accessor = [T('M.P', declined=['accessor:unmappedAddress']), x]
    same_key('declined-accessor', 'a declined accessor is no gap of any facet', accessor, accessor, None)
    gathered('same-key-contents', '§4')
    case('same-key-unobserved', '§4', 'two items and an incomplete other side', doc([x, y]),
         doc(lost={'__swift5_types': {'nullReference': 1}}), rows(tr('M.P', 'unobserved', 2, 0)),
         tot('type', 2, 0, unobservedBefore=2))
    gather()
    for name, why, entry in (
            ('unrecognized-flags', 'the facet flags has a gap',
             T('M.P', unrecognizedFlags=1073741824, declined=['trailing:unrecognizedFlags'])),
            ('declined-generic', 'the facet parameters has a gap', T('M.P', declined=['generic:genericFlags'])),
            ('superclass-without-text', 'the facet superclass has a gap',
             K('M.P', superclass=ref(declined='textLimit'))),
            ('requirement-without-text', 'the facet requirements has a gap',
             T('M.P', generic=G([PA()], [Q(None, declined='requirementFlags')]))),
            ('field-declined', 'a field has a gap', T('M.P', [F('x', 'Swift.Int', declined='fieldFlags')])),
            ('field-type-declined', 'a field has a gap', T('M.P', [F('x', typ=ref(declined='textLimit'))])),
            ('field-without-name', 'a field has no name', T('M.P', [F(None, 'Swift.Int')]))):
        same_key('gap-' + name, why + ', so equal items are still ambiguous', [entry, x], [entry, x])
    gathered('same-key-gaps', '§4')
    absent_twice = doc([T('M.P', meta='absent'), T('M.P', meta='absent')])
    same('same-key-gap-field-metadata-absent', '§4, §5.1', 'the facet fields has a gap when fieldMetadata is not '
         'read: fields nobody could read do not make two items equal', absent_twice,
         rows(tr('M.P', 'ambiguous', 2, 2)), tot('type', 2, 2, ambiguousBefore=2, ambiguousAfter=2))

    same('same-key-protocols-equal', '§4', 'two protocols of one name, equal and complete',
         doc(protocols=[P('M.P', [R('method')]), P('M.P', [R('getter')])]), rows(),
         tot('protocol', 2, 2, unchanged=2))
    case('same-key-protocols-differ', '§4', 'two protocols of one name, one changed',
         doc(protocols=[P('M.P', [R('method')]), P('M.P', [R('getter')])]),
         doc(protocols=[P('M.P', [R('method')]), P('M.P', [R('setter')])]),
         rows(pr('M.P', 'ambiguous', 2, 2)), tot('protocol', 2, 2, ambiguousBefore=2, ambiguousAfter=2))
    case('same-key-protocols-gap', '§4', 'a requirement with a gap',
         doc(protocols=[P('M.P'), P('M.P', [R('method', declined='requirementKind:9')])]),
         doc(protocols=[P('M.P'), P('M.P', [R('method', declined='requirementKind:9')])]),
         rows(pr('M.P', 'ambiguous', 2, 2)))
    cond = dict(conditions=[Q('A: Swift.Equatable')])
    case('same-key-conformances-equal', '§4', 'equal conformances in another order',
         doc(conformances=[C('M.A', 'M.P'), C('M.A', 'M.P', **cond)]),
         doc(conformances=[C('M.A', 'M.P', **cond), C('M.A', 'M.P')]), rows(),
         tot('conformance', 2, 2, unchanged=2))
    case('same-key-conformances-differ', '§4', 'one condition is another',
         doc(conformances=[C('M.A', 'M.P'), C('M.A', 'M.P', **cond)]),
         doc(conformances=[C('M.A', 'M.P'), C('M.A', 'M.P', conditions=[Q('A: Swift.Hashable')])]),
         rows(cr('M.A', 'M.P', 'ambiguous', 2, 2)),
         tot('conformance', 2, 2, ambiguousBefore=2, ambiguousAfter=2))
    case('same-key-associated-equal', '§4', 'equal witnesses under one key',
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int'), W('E', 'Swift.String'))]),
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.String'), W('E', 'Swift.Int'))]), rows(),
         tot('associatedType', 2, 2, unchanged=2))
    case('same-key-associated-differ', '§4', 'one witness is another',
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int'), W('E', 'Swift.String'))]),
         doc(associated=[A('M.A', 'M.P', W('E', 'Swift.Int'), W('E', 'Swift.Bool'))]),
         rows(ar('M.A', 'M.P', 'E', 'ambiguous', 2, 2)),
         tot('associatedType', 2, 2, ambiguousBefore=2, ambiguousAfter=2))
    case('same-key-layouts-equal', '§4', 'equal layouts under one key', doc(layouts=[L('M.A'), L('M.A', 16)]),
         doc(layouts=[L('M.A', 16), L('M.A')]), rows(), tot('layout', 2, 2, unchanged=2))
    case('same-key-layouts-differ', '§4', 'one size is another', doc(layouts=[L('M.A'), L('M.A', 16)]),
         doc(layouts=[L('M.A'), L('M.A', 24)]), rows(lr('M.A', 'ambiguous', 2, 2)),
         tot('layout', 2, 2, ambiguousBefore=2, ambiguousAfter=2))


# ---------------------------------------------------------------------------- §5.1: types

def type_pair(name, rule, why, before, after, disposition=None, **parts):
    """One type on each side."""
    keyed(name, rule, why, 'types', before['name'], renamed(before), renamed(after), disposition, **parts)


def type_facets():
    x = F('x', 'Swift.Int')
    flags = dict(unrecognizedFlags=1073741824, declined=['trailing:unrecognizedFlags'])
    reason = 'trailing:unrecognizedFlags'

    def flag_gaps(**side):
        return [gp('flags', **{k: 'unrecognizedFlags' for k in side})] + [
            gp(facet, **side) for facet in ('traits', 'parameters', 'requirements', 'conditionalProtocols')]

    gather()
    type_pair('type-flags-gap-after', '§5.1', 'unrecognized flags are a gap, and so is all that trailing covers',
              T('M.S', [x], traits=['noncopyable']), T('M.S', [x], **flags), 'notCompared',
              gaps=flag_gaps(after=reason))
    type_pair('type-flags-gap-before', '§5.1', 'the same on the before side', T('M.S', [x], **flags),
              T('M.S', [x]), 'notCompared', gaps=flag_gaps(before=reason))
    type_pair('type-flags-gap-both', '§1, §5', 'both failed in the same way: still not compared',
              T('M.S', [x], **flags), T('M.S', [x], **flags), 'notCompared',
              gaps=flag_gaps(before=reason, after=reason))

    type_pair('type-kind-struct-to-class', '§5.1', 'the kind changed, the field texts did not', T('M.S', [x]),
              K('M.S', [x]), 'changed', changes=[ch('kind', 'struct', 'class')])
    type_pair('type-kind-struct-to-enum', '§5.1', '0 and none differ for the case counts', T('M.S', [x]),
              E('M.S', [F('b')]), 'changed',
              changes=[ch('kind', 'struct', 'enum'), ch('payloadCases', after=0), ch('emptyCases', after=1)],
              fields=[fe('b', 'added', after='case b'), fe('x', 'removed', before='let x: Swift.Int')])
    type_pair('type-private-false-to-true', '§5.1, §7', 'a change writes false', T('M.S'),
              T('M.S', private=True), 'changed', changes=[ch('private', False, True)])
    type_pair('type-private-true-to-false', '§5.1, §7', 'a change writes false', T('M.S', private=True),
              T('M.S'), 'changed', changes=[ch('private', True, False)])
    gathered('type-flags-kind-private', '§5, §5.1')
    gather()
    for trait in ('actor', 'defaultActor', 'noncopyable', 'nonescapable'):
        type_pair('type-trait-' + trait, '§5.1', 'none against a list of one trait', K('M.S'),
                  K('M.S', traits=[trait]), 'changed', changes=[ch('traits', after=[trait])])
    type_pair('type-trait-removed', '§5.1', 'only the four traits are in the value',
              K('M.S', traits=['actor', 'defaultActor', 'vtable']), K('M.S', traits=['actor', 'overrideTable']),
              'changed', changes=[ch('traits', ['actor', 'defaultActor'], ['actor'])])
    type_pair('type-other-traits', '§5.1', 'how the compiler built the metadata is not compared',
              K('M.S', traits=['defaultOverrideTable', 'layoutString', 'overrideTable', 'vtable']),
              K('M.S', traits=['foreignInitialization', 'importInfo', 'negativeImmediateMembers',
                               'resilientSuperclass', 'singletonInitialization']))

    gathered('type-traits', '§5.1')
    gather()
    def gen(*parameters, **more):
        return T('M.S', traits=['generic'], generic=G(parameters, **more))

    for name, why, old, new in (
            ('added', 'one more parameter', [PA('A')], [PA('A'), PA('B')]),
            ('renamed', 'the name is the value', [PA('A')], [PA('B')])):
        type_pair('type-parameter-' + name, '§5.1', why, gen(*old), gen(*new), 'changed',
                  changes=[ch('parameters', [p['name'] for p in old], [p['name'] for p in new])])
    type_pair('type-parameter-first', '§5.1', 'none against a list', T('M.S'), gen(PA('A')), 'changed',
              changes=[ch('parameters', after=['A'])])
    type_pair('type-parameter-pack', '§5.1', 'a pack is written after each', gen(PA('A')), gen(PA('A', 'pack')),
              'changed', changes=[ch('parameters', ['A'], ['each A'])])
    type_pair('type-parameter-value', '§5.1', 'a value parameter is written after let', gen(PA('A')),
              gen(PA('A', 'value')), 'changed', changes=[ch('parameters', ['A'], ['let A'])])
    type_pair('type-parameters-without-names', '§5.1', '# and the position from 0, after each and let',
              gen(PA('A'), PA('B'), PA('A1'), PA('B1')),
              gen(PA(None), PA(None, 'pack'), PA('A1'), PA(None, 'value')), 'changed',
              changes=[ch('parameters', ['A', 'B', 'A1', 'B1'], ['#0', 'each #1', 'A1', 'let #3'])])
    type_pair('type-parameter-key-flag', '§5.1', 'the key flag is not compared', gen(PA('A')),
              gen({'kind': 'type', 'name': 'A'}))

    gathered('type-parameters', '§5.1')
    gather()
    eq, hs = Q('A: Swift.Equatable'), Q('A: Swift.Hashable')

    def req(*requirements):
        return gen(PA('A'), requirements=list(requirements))

    type_pair('type-requirement-added', '§5.1', 'none against a list', req(), req(eq), 'changed',
              changes=[ch('requirements', after=['A: Swift.Equatable'])])
    type_pair('type-requirement-order', '§5.1', 'the list is compared in order', req(eq, hs), req(hs, eq),
              'changed', changes=[ch('requirements', ['A: Swift.Equatable', 'A: Swift.Hashable'],
                                     ['A: Swift.Hashable', 'A: Swift.Equatable'])])
    lost = 'textLimit'
    for name, why, entry, expected in (
            ('own-declined', 'its own reason comes first',
             Q(None, declined='objcProtocolReference', type=ref(declined=lost)), 'objcProtocolReference'),
            ('subject', 'else the reason of subject, the first in that order',
             dict(Q(None), subject=ref(declined='invalidText'), type=ref(declined=lost)), 'invalidText'),
            ('type', 'else the reason of type',
             Q(None, type=ref(declined=lost), protocol={'declined': 'importName'}), lost),
            ('protocol', 'else the reason of protocol', Q(None, protocol={'declined': 'importName'}),
             'importName'),
            ('no-reason', 'the document gives none', Q(None), 'noText')):
        type_pair('type-requirement-gap-' + name, '§5.4', why, req(eq), req(entry), 'notCompared',
                  gaps=[gp('requirements', after=expected)])
    type_pair('type-requirement-gap-first-entry', '§5.1', 'the first requirement without a text gives the reason',
              req(Q(None, declined='sameConformance'), Q(None, declined='requirementFlags')), req(eq),
              'notCompared', gaps=[gp('requirements', before='sameConformance')])
    type_pair('type-declined-generic', '§5.1', 'the reason is the whole string part:reason', req(eq),
              T('M.S', traits=['generic'], declined=['generic:genericParameter']), 'notCompared',
              gaps=[gp(f, after='generic:genericParameter')
                    for f in ('traits', 'parameters', 'requirements', 'conditionalProtocols')])
    gathered('type-requirements', '§5.1, §5.4')
    gather()
    type_pair('type-declined-trailing', '§5.1', 'trailing covers the same four facets; kind, private and '
              'fields stay', T('M.S', [x], traits=['noncopyable']),
              T('M.S', [x], private=True, declined=['trailing:invertedProtocols']), 'changed',
              changes=[ch('private', False, True)],
              gaps=[gp(f, after='trailing:invertedProtocols')
                    for f in ('traits', 'parameters', 'requirements', 'conditionalProtocols')])
    type_pair('type-declined-generic-and-trailing', '§5', 'the first part in the list order',
              T('M.S', declined=['accessor:unmappedAddress', 'generic:genericFlags', 'trailing:prespecialized']),
              T('M.S'), 'notCompared',
              gaps=[gp(f, before='generic:genericFlags')
                    for f in ('traits', 'parameters', 'requirements', 'conditionalProtocols')])
    type_pair('type-declined-accessor', '§5.1', 'the accessor is in no facet',
              T('M.S', declined=['accessor:unmappedAddress']), T('M.S'))
    type_pair('type-conditional-added', '§5.1', 'a condition on Copyable', gen(PA('A')),
              gen(PA('A'), conditional=['Copyable']), 'changed',
              changes=[ch('conditionalProtocols', after=['Copyable'])])
    type_pair('type-conditional-changed', '§5.1', 'one protocol more', gen(PA('A'), conditional=['Copyable']),
              gen(PA('A'), conditional=['Copyable', 'Escapable']), 'changed',
              changes=[ch('conditionalProtocols', ['Copyable'], ['Copyable', 'Escapable'])])

    gathered('type-declined-parts-and-conditions', '§5.1')
    gather()
    base, other = ref('M.Base'), ref('M.Other')
    type_pair('type-superclass-added', '§5.1', 'none against a text', K('M.S'), K('M.S', superclass=base),
              'changed', changes=[ch('superclass', after='M.Base')])
    type_pair('type-superclass-removed', '§5.1', 'a text against none', K('M.S', superclass=base), K('M.S'),
              'changed', changes=[ch('superclass', before='M.Base')])
    type_pair('type-superclass-changed', '§5.1', 'two texts', K('M.S', superclass=base),
              K('M.S', superclass=other), 'changed', changes=[ch('superclass', 'M.Base', 'M.Other')])
    lame = ref(declined='textLimit')
    type_pair('type-superclass-gap-against-none', '§5', 'a gap on either side is a gap, not a change',
              K('M.S', superclass=lame), K('M.S'), 'notCompared', gaps=[gp('superclass', before='textLimit')])
    type_pair('type-superclass-gap-against-text', '§5', 'a gap on either side is a gap, not a change',
              K('M.S', superclass=base), K('M.S', superclass=lame), 'notCompared',
              gaps=[gp('superclass', after='textLimit')])
    type_pair('type-superclass-gap-both', '§1', 'the same failure twice is not equality',
              K('M.S', superclass=lame), K('M.S', superclass=lame), 'notCompared',
              gaps=[gp('superclass', 'textLimit', 'textLimit')])

    gathered('type-superclass', '§5.1')
    gather()
    type_pair('enum-case-gains-payload', '§5.1, §6', 'the case counts move with it; a is left out of the order',
              E('M.S', [F('a'), F('b')]), E('M.S', [F('a', 'Swift.Int'), F('b')]), 'changed',
              changes=[ch('payloadCases', 0, 1), ch('emptyCases', 2, 1)],
              fields=[fe('a', 'changed', 'case a', 'case a(Swift.Int)')])
    type_pair('enum-case-of-empty-payload', '§5.1', 'a case can have a type and count as empty',
              E('M.S', [F('a', '()')]), E('M.S', [F('a', '()')], payloadCases=0, emptyCases=1), 'changed',
              changes=[ch('payloadCases', 1, 0), ch('emptyCases', 0, 1)])

    type_pair('type-fields-absent-after', '§6', 'only the facet fields is a gap: no entries, no order',
              T('M.S', [x, F('y', 'Swift.Int')]), T('M.S', meta='absent'), 'notCompared',
              gaps=[gp('fields', after='absent')])
    type_pair('type-fields-declined-before', '§6', 'the state of the side that is not read',
              T('M.S', meta='declined:unmappedAddress'), T('M.S', [x]), 'notCompared',
              gaps=[gp('fields', before='declined:unmappedAddress')])
    type_pair('type-fields-absent-both', '§1, §6', 'not read on both sides is not equality',
              T('M.S', meta='absent'), T('M.S', meta='absent'), 'notCompared',
              gaps=[gp('fields', 'absent', 'absent')])
    type_pair('type-fields-two-states', '§6', 'each side has its own state', T('M.S', meta='absent'),
              T('M.S', meta='declined:misalignedAddress'), 'notCompared',
              gaps=[gp('fields', 'absent', 'declined:misalignedAddress')])
    type_pair('type-fields-gap-with-change', '§5', 'a change wins over a gap; the row holds both',
              T('M.S', meta='absent'), T('M.S', meta='absent', private=True), 'changed',
              changes=[ch('private', False, True)], gaps=[gp('fields', 'absent', 'absent')])

    gathered('type-case-counts-and-field-state', '§5.1, §6')
    type_pair('type-many-facets', '§5, §7', 'changes are listed in the order of the table',
              K('M.S', [F('a', 'Swift.Int'), F('b', 'Swift.Int')], traits=['generic'], superclass=base,
                generic=G([PA('A')], [eq])),
              K('M.S', [F('b', 'Swift.Int'), F('a', 'Swift.Int')], private=True, traits=['actor', 'generic'],
                superclass=other, generic=G([PA('A'), PA('B')], [hs], ['Copyable'])), 'changed',
              changes=[ch('private', False, True), ch('traits', after=['actor']),
                       ch('parameters', ['A'], ['A', 'B']),
                       ch('requirements', ['A: Swift.Equatable'], ['A: Swift.Hashable']),
                       ch('conditionalProtocols', after=['Copyable']), ch('superclass', 'M.Base', 'M.Other'),
                       ch('fieldOrder', ['a', 'b'], ['b', 'a'])])


# ---------------------------------------------------------------------------- §5.2: protocols

def protocol_pair(name, rule, why, before, after, disposition=None, **parts):
    keyed(name, rule, why, 'protocols', before['name'], renamed(before), renamed(after), disposition, **parts)


def protocol_facets():
    def p(*requirements, **extra):
        return P('M.P', requirements, **extra)

    signature = Q('Self: Swift.Equatable', 'Self')
    flags = dict(unrecognizedFlags=4194304, declined=['requirementSignature:unrecognizedFlags'])
    reason = 'requirementSignature:unrecognizedFlags'
    tail = ('requirementSignature', 'requirements', 'associatedTypes')
    gather()
    protocol_pair('protocol-flags-gap', '§5.2', 'unrecognized flags, and nothing after the fixed part is read',
                  p(R('method'), signature=[signature]), p(**flags), 'notCompared',
                  gaps=[gp('flags', after='unrecognizedFlags')] + [gp(f, after=reason) for f in tail])
    protocol_pair('protocol-flags-gap-both', '§1', 'the same failure twice', p(**flags), p(**flags),
                  'notCompared', gaps=[gp('flags', 'unrecognizedFlags', 'unrecognizedFlags')]
                  + [gp(f, reason, reason) for f in tail])
    for facet in ('private', 'classConstrained', 'resilient'):
        protocol_pair('protocol-%s-on' % facet, '§5.2, §7', 'false to true', p(), p(**{facet: True}), 'changed',
                      changes=[ch(facet, False, True)])
        protocol_pair('protocol-%s-off' % facet, '§5.2, §7', 'true to false', p(**{facet: True}), p(), 'changed',
                      changes=[ch(facet, True, False)])
    protocol_pair('protocol-special', '§5.2', 'none against a string', p(), p(special='error'), 'changed',
                  changes=[ch('special', after='error')])
    gathered('protocol-flags-and-properties', '§5.2')
    gather()
    protocol_pair('protocol-signature-added', '§5.2', 'a new base requirement in the signature', p(),
                  p(signature=[signature]), 'changed',
                  changes=[ch('requirementSignature', after=['Self: Swift.Equatable'])])
    protocol_pair('protocol-signature-entry-without-text', '§5.2', 'the first entry without a text',
                  p(signature=[signature]),
                  p(signature=[signature, Q(None, declined='sameConformance'), Q(None, declined='zz')]),
                  'notCompared', gaps=[gp('requirementSignature', after='sameConformance')])
    protocol_pair('protocol-signature-declined', '§5.2', 'the signature failed, so all after it did',
                  p(R('method')), p(declined=['requirementSignature:unmappedAddress']), 'notCompared',
                  gaps=[gp(f, after='requirementSignature:unmappedAddress') for f in tail])

    gathered('protocol-signature', '§5.2')
    gather()
    def words(name, entry, text):
        protocol_pair('protocol-requirement-' + name, '§5.2', 'the words of one requirement', p(), p(entry),
                      'changed', changes=[ch('requirements', after=[text])])

    words('getter', R('getter', instance=True), 'getter instance')
    words('method-all', R('method', instance=True, **{'async': True}, default='0x10'),
          'method instance async default')
    words('coroutine', R('readCoroutine', instance=True, calleeAllocated=True), 'readCoroutine instance calleeAllocated')
    words('associated-default-type', R('associatedType', associatedType='Element', defaultType=ref('Swift.Int')),
          'associatedType Element = Swift.Int')
    words('associated-default', R('associatedType', associatedType='Element', default='0x10'),
          'associatedType Element default')
    words('static-init', R('init'), 'init')
    words('base', R('baseProtocol'), 'baseProtocol')
    words('conformance', R('associatedConformance', default='0x10'), 'associatedConformance default')

    gathered('protocol-requirement-words', '§5.2')
    gather()
    method = R('method', instance=True)
    for name, why, new, text in (
            ('made-async', 'async is a word of the string', dict(method, **{'async': True}), 'method instance async'),
            ('given-default', 'default when there is one', dict(method, default='0x10'), 'method instance default'),
            ('made-static', 'instance is left out', R('method'), 'method'),
            ('other-kind', 'the kind is the first word', R('setter', instance=True), 'setter instance')):
        protocol_pair('protocol-requirement-' + name, '§5.2', why, p(method), p(new), 'changed',
                      changes=[ch('requirements', ['method instance'], [text])])
    protocol_pair('protocol-requirements-order', '§5.2', 'one string for each, in order',
                  p(R('getter'), R('setter')), p(R('setter'), R('getter')), 'changed',
                  changes=[ch('requirements', ['getter', 'setter'], ['setter', 'getter'])])
    protocol_pair('protocol-requirements-one-more', '§5.2', 'two equal strings are two entries', p(R('method')),
                  p(R('method'), R('method')), 'changed',
                  changes=[ch('requirements', ['method'], ['method', 'method'])])

    gathered('protocol-requirement-changes', '§5.2')
    gather()
    for name, why, entry, expected in (
            ('unknown-kind', 'an entry with declined', {'declined': 'requirementKind:9'}, 'requirementKind:9'),
            ('unrecognized-flags', 'an entry with unrecognized flags',
             R('method', unrecognizedFlags=64, declined='unrecognizedFlags'), 'unrecognizedFlags'),
            ('flags-without-declined', 'unrecognizedFlags is the reason when there is no declined',
             R('method', unrecognizedFlags=64), 'unrecognizedFlags'),
            ('default-type', 'a defaultType without a text gives its reason',
             R('associatedType', defaultType=ref(declined='textLimit')), 'textLimit')):
        protocol_pair('protocol-requirement-gap-' + name, '§5.2, §5.4', why, p(method), p(entry), 'notCompared',
                      gaps=[gp('requirements', after=expected)])
    protocol_pair('protocol-requirement-gap-first', '§5.2', 'the first such entry gives the reason',
                  p({'declined': 'requirementKind:9'}, R('method', defaultType=ref(declined='textLimit'))), p(method),
                  'notCompared', gaps=[gp('requirements', before='requirementKind:9')])
    protocol_pair('protocol-requirements-declined', '§5.2', 'the requirements failed; the signature was read',
                  p(method, signature=[signature]),
                  p(declined=['requirements:unmappedAddress']), 'changed',
                  changes=[ch('requirementSignature', ['Self: Swift.Equatable'])],
                  gaps=[gp(f, after='requirements:unmappedAddress') for f in ('requirements', 'associatedTypes')])

    gathered('protocol-requirement-gaps', '§5.2, §5.4')
    gather()
    def assoc(*names):
        return p(*[R('associatedType', associatedType=n) for n in names], associated=names)

    protocol_pair('protocol-associated-renamed', '§5.2', 'both facets carry the name', assoc('Element'),
                  assoc('Item'), 'changed',
                  changes=[ch('requirements', ['associatedType Element'], ['associatedType Item']),
                           ch('associatedTypes', ['Element'], ['Item'])])
    protocol_pair('protocol-associated-order', '§5.2', 'the names in order', assoc('A', 'B'), assoc('B', 'A'),
                  'changed', changes=[ch('requirements', ['associatedType A', 'associatedType B'],
                                         ['associatedType B', 'associatedType A']),
                                      ch('associatedTypes', ['A', 'B'], ['B', 'A'])])
    protocol_pair('protocol-associated-names-declined', '§5.2', 'only associatedTypes is a gap; the entries lose '
                  'their names', assoc('Element'),
                  p(R('associatedType'), declined=['associatedTypes:associatedTypeNames']), 'changed',
                  changes=[ch('requirements', ['associatedType Element'], ['associatedType'])],
                  gaps=[gp('associatedTypes', after='associatedTypes:associatedTypeNames')])
    protocol_pair('protocol-many-facets', '§5.2, §7', 'changes in the order of the table', p(),
                  p(method, signature=[signature], private=True, classConstrained=True, resilient=True,
                    special='error'), 'changed',
                  changes=[ch('private', False, True), ch('classConstrained', False, True),
                           ch('resilient', False, True), ch('special', after='error'),
                           ch('requirementSignature', after=['Self: Swift.Equatable']),
                           ch('requirements', after=['method instance'])])
    gathered('protocol-associated-names-and-order', '§5.2, §7')


# ---------------------------------------------------------------------------- §5.3, §5.4

def conformance_pair(name, rule, why, before=None, after=None, disposition=None, **parts):
    keyed(name, rule, why, 'conformances', 'M.A', lambda k: [C(k, 'M.P', **(before or {}))],
          lambda k: [C(k, 'M.P', **(after or {}))], disposition, **parts)


def conformance_facets():
    eq = Q('A: Swift.Equatable')
    actor, other = ref('Swift.MainActor'), ref('M.Actor')
    module = {'form': 'direct', 'kind': 'module', 'name': 'M', 'address': '0x300'}
    flags = dict(unrecognizedFlags=2097152, declined=['trailing:unrecognizedFlags'])
    reason = 'trailing:unrecognizedFlags'
    gather()
    conformance_pair('conformance-flags-gap', '§5.3', 'unrecognized flags and trailing', {}, flags,
                     'notCompared', gaps=[gp('flags', after='unrecognizedFlags'), gp('conditions', after=reason),
                                          gp('globalActor', after=reason),
                                          gp('retroactiveContext', after=reason)])
    for trait in ('retroactive', 'conformanceOfProtocol'):
        conformance_pair('conformance-trait-' + trait, '§5.3', 'none against a list', {}, {'traits': [trait]},
                         'changed', changes=[ch('traits', after=[trait])])
    conformance_pair('conformance-other-traits', '§5.3', 'the other traits are not compared',
                     {'traits': ['genericWitnessTable', 'resilientWitnesses']},
                     {'traits': ['globalActorIsolation', 'synthesizedNonunique']})
    conformance_pair('conformance-made-conditional', '§5.3', 'none against a list', {}, {'conditions': [eq]},
                     'changed', changes=[ch('conditions', after=['A: Swift.Equatable'])])
    conformance_pair('conformance-other-condition', '§5.3', 'another text', {'conditions': [eq]},
                     {'conditions': [Q('A: Swift.Hashable')]}, 'changed',
                     changes=[ch('conditions', ['A: Swift.Equatable'], ['A: Swift.Hashable'])])
    conformance_pair('conformance-condition-without-text', '§5.3', 'the first entry without a text',
                     {'conditions': [eq]}, {'conditions': [eq, Q(None)]}, 'notCompared',
                     gaps=[gp('conditions', after='noText')])
    gathered('conformance-flags-traits-conditions', '§5.3')
    gather()
    conformance_pair('conformance-declined-conditions', '§5.3', 'conditions covers globalActor, not the context',
                     {'conditions': [eq]}, {'declined': ['conditions:unmappedAddress']}, 'notCompared',
                     gaps=[gp(f, after='conditions:unmappedAddress') for f in ('conditions', 'globalActor')])
    conformance_pair('conformance-declined-trailing', '§5.3', 'trailing covers all three', {},
                     {'declined': ['trailing:unmappedAddress']}, 'notCompared',
                     gaps=[gp(f, after='trailing:unmappedAddress')
                           for f in ('conditions', 'globalActor', 'retroactiveContext')])
    conformance_pair('conformance-declined-witnesses', '§5.3', 'witnesses covers globalActor alone', {},
                     {'declined': ['witnesses:unmappedAddress']}, 'notCompared',
                     gaps=[gp('globalActor', after='witnesses:unmappedAddress')])
    conformance_pair('conformance-declined-global-actor', '§5.3', 'the part of the facet', {'globalActor': actor},
                     {'declined': ['globalActor:unmappedAddress']}, 'notCompared',
                     gaps=[gp('globalActor', after='globalActor:unmappedAddress')])
    conformance_pair('conformance-declined-witness-table', '§5.3', 'the witness table is in no facet', {},
                     {'declined': ['witnessTable:unmappedAddress']})
    conformance_pair('conformance-declined-first-part', '§5', 'the first part that applies, in the list order',
                     {'declined': ['trailing:unmappedAddress', 'witnessTable:unmappedAddress']},
                     {'declined': ['conditions:unmappedAddress', 'witnesses:unmappedAddress']}, 'notCompared',
                     gaps=[gp('conditions', 'trailing:unmappedAddress', 'conditions:unmappedAddress'),
                           gp('globalActor', 'trailing:unmappedAddress', 'conditions:unmappedAddress'),
                           gp('retroactiveContext', before='trailing:unmappedAddress')])
    gathered('conformance-declined-parts', '§5, §5.3')
    gather()
    conformance_pair('conformance-actor-added', '§5.3', 'none against a text', {}, {'globalActor': actor},
                     'changed', changes=[ch('globalActor', after='Swift.MainActor')])
    conformance_pair('conformance-actor-changed', '§5.3', 'two texts', {'globalActor': actor},
                     {'globalActor': other}, 'changed',
                     changes=[ch('globalActor', 'Swift.MainActor', 'M.Actor')])
    conformance_pair('conformance-actor-without-text', '§5.4', 'the reason of the type reference',
                     {'globalActor': actor}, {'globalActor': ref(declined='textLimit')}, 'notCompared',
                     gaps=[gp('globalActor', after='textLimit')])
    traits = {'traits': ['retroactive']}
    conformance_pair('conformance-context-label', '§5.3', 'the value is the label', traits,
                     dict(traits, retroactiveContext=module), 'changed',
                     changes=[ch('retroactiveContext', after='M')])
    conformance_pair('conformance-context-symbol', '§5.3', 'a label can be a symbol',
                     {'retroactiveContext': module},
                     {'retroactiveContext': {'form': 'indirect', 'symbol': '$s1NMXM'}}, 'changed',
                     changes=[ch('retroactiveContext', 'M', '$s1NMXM')])
    conformance_pair('conformance-context-no-name', '§5.4', 'no label and no reason',
                     {'retroactiveContext': module},
                     {'retroactiveContext': {'form': 'direct', 'kind': 'anonymous', 'address': '0x300'}},
                     'notCompared', gaps=[gp('retroactiveContext', after='noName')])
    conformance_pair('conformance-context-declined', '§5.4', 'the reason of the reference',
                     {'retroactiveContext': {'form': 'indirect', 'declined': 'importName'}},
                     {'retroactiveContext': module}, 'notCompared',
                     gaps=[gp('retroactiveContext', before='importName')])
    conformance_pair('conformance-many-facets', '§5.3, §7', 'changes in the order of the table', {},
                     {'traits': ['conformanceOfProtocol', 'retroactive'], 'conditions': [eq],
                      'globalActor': actor, 'retroactiveContext': module}, 'changed',
                     changes=[ch('traits', after=['conformanceOfProtocol', 'retroactive']),
                              ch('conditions', after=['A: Swift.Equatable']),
                              ch('globalActor', after='Swift.MainActor'), ch('retroactiveContext', after='M')])
    gathered('conformance-actor-and-context', '§5.3, §5.4')


def other_facets():
    def assoc(name, rule, why, old, new, disposition, **parts):
        keyed(name, rule, why, 'associated', 'M.A', lambda k: [A(k, 'M.P', W('E', old))],
              lambda k: [A(k, 'M.P', W('E', new))], disposition, **parts)

    gather()
    assoc('associated-type-changed', '§5.4', 'another witness', 'Swift.Int', 'Swift.String', 'changed',
          changes=[ch('type', 'Swift.Int', 'Swift.String')])
    assoc('associated-type-gap', '§5.4', 'the reason of the type reference', 'Swift.Int',
          ref(declined='textLimit'), 'notCompared', gaps=[gp('type', after='textLimit')])
    assoc('associated-type-gap-both', '§1', 'two failures are not equality', ref(declined='textLimit'),
          ref(declined='invalidText'), 'notCompared', gaps=[gp('type', 'textLimit', 'invalidText')])
    assoc('associated-mangled-only', '§1', 'the raw mangled bytes are not compared',
          ref('Swift.Int', mangled='Si'), ref('Swift.Int', mangled='_____'), None)
    gathered('associated-facet', '§5.4, §1')
    case('associated-renamed', '§1', 'another name is one removed and one added',
         doc(associated=[A('M.A', 'M.P', W('Element', 'Swift.Int'))]),
         doc(associated=[A('M.A', 'M.P', W('Item', 'Swift.Int'))]),
         rows(ar('M.A', 'M.P', 'Element', 'removed', 1, 0), ar('M.A', 'M.P', 'Item', 'added', 0, 1)),
         tot('associatedType', 1, 1, removed=1, added=1))

    def layout(name, why, old, new, changes):
        keyed('layout-' + name, '§5.4', why, 'layouts', 'M.A', lambda k: [dict(old, type=ref(k))],
              lambda k: [dict(new, type=ref(k))], 'changed', changes=changes)

    gather()
    layout('size', 'the integers', L('M.A'), L('M.A', size=16), [ch('size', 8, 16)])
    layout('size-to-zero', '0 is a value', L('M.A'), L('M.A', size=0), [ch('size', 8, 0)])
    layout('alignment', 'the integers', L('M.A'), L('M.A', alignment=4), [ch('alignment', 8, 4)])
    layout('stride', 'the integers', L('M.A'), L('M.A', stride=16), [ch('stride', 8, 16)])
    layout('extra-inhabitants', '0 against 1', L('M.A'), L('M.A', extra_inhabitants=1),
           [ch('extraInhabitants', 0, 1)])
    layout('takable-off', 'a key left out is false', L('M.A'), L('M.A', takable=False),
           [ch('bitwiseTakable', True, False)])
    layout('takable-on', 'false against true', L('M.A', takable=False), L('M.A'),
           [ch('bitwiseTakable', False, True)])
    layout('all', 'changes in the order of the table', L('M.A', 1, 1, 1, 0, False), L('M.A', 2, 2, 2, 2, True),
           [ch('size', 1, 2), ch('alignment', 1, 2), ch('stride', 1, 2), ch('extraInhabitants', 0, 2),
            ch('bitwiseTakable', False, True)])
    gathered('layout-facets', '§5.4')


# ---------------------------------------------------------------------------- §6: fields

def fields():
    x, y = F('x', 'Swift.Int'), F('y', 'Swift.Int')

    def s(*entries, **extra):
        return T('M.S', entries, **extra)

    def changed(name, why, before, after, *entries, **parts):
        type_pair(name, '§6', why, before, after, 'changed', fields=list(entries), **parts)

    gather()
    changed('field-added', 'one side only', s(x), s(x, y), fe('y', 'added', after='let y: Swift.Int'))
    changed('field-first', 'from no field to one', s(), s(x), fe('x', 'added', after='let x: Swift.Int'))
    changed('field-removed', 'one side only', s(x, y), s(x), fe('y', 'removed', before='let y: Swift.Int'))
    changed('field-renamed', 'one added and one removed, no pair proposed', s(x), s(F('w', 'Swift.Int')),
            fe('w', 'added', after='let w: Swift.Int'), fe('x', 'removed', before='let x: Swift.Int'))
    changed('field-retyped', 'equal names, other texts', s(x), s(F('x', 'Swift.String')),
            fe('x', 'changed', 'let x: Swift.Int', 'let x: Swift.String'))
    changed('field-let-to-var', 'var when mutable', s(x), s(F('x', 'Swift.Int', var=True)),
            fe('x', 'changed', 'let x: Swift.Int', 'var x: Swift.Int'))
    changed('field-artificial', 'artificial in front', s(x), s(F('x', 'Swift.Int', artificial=True)),
            fe('x', 'changed', 'let x: Swift.Int', 'artificial let x: Swift.Int'))
    changed('field-artificial-var', 'artificial in front of var', s(),
            s(F('$x', 'Swift.Int', artificial=True, var=True)),
            fe('$x', 'added', after='artificial var $x: Swift.Int'))
    changed('field-in-class', 'the same texts in a class', K('M.S'), K('M.S', [F('x', 'Swift.Int', var=True)]),
            fe('x', 'added', after='var x: Swift.Int'))
    changed('case-added', 'a case without a payload', E('M.S', [F('a')]), E('M.S', [F('a'), F('b')]),
            fe('b', 'added', after='case b'), changes=[ch('emptyCases', 1, 2)])
    changed('case-indirect', 'indirect in front', E('M.S', [F('a', 'M.S')]),
            E('M.S', [F('a', 'M.S', indirect=True)]),
            fe('a', 'changed', 'case a(M.S)', 'indirect case a(M.S)'))
    changed('case-artificial-indirect', 'artificial stands in front of indirect', E('M.S', [F('a', 'M.S')]),
            E('M.S', [F('a', 'M.S', indirect=True, artificial=True)]),
            fe('a', 'changed', 'case a(M.S)', 'artificial indirect case a(M.S)'))
    changed('case-payload-type', 'another payload', E('M.S', [F('a', 'Swift.Int')]),
            E('M.S', [F('a', '(x: Swift.Int, Swift.Bool)')]),
            fe('a', 'changed', 'case a(Swift.Int)', 'case a((x: Swift.Int, Swift.Bool))'))

    gathered('fields-by-name', '§6')
    gather()
    lame = F('y', typ=ref(declined='textLimit'))
    changed('field-added-with-gap', 'added though it has a gap: the reason and no text', s(x), s(x, lame),
            fe('y', 'added', gapAfter='textLimit'))
    changed('field-removed-with-gap', 'removed though it has a gap', s(x, lame), s(x),
            fe('y', 'removed', gapBefore='textLimit'))
    for name, why, before, after, entry in (
            ('after', 'a gap on one side', s(y), s(lame), fe('y', 'notCompared', before='let y: Swift.Int',
                                                             gapAfter='textLimit')),
            ('before', 'a gap on the other side', s(lame), s(y), fe('y', 'notCompared', after='let y: Swift.Int',
                                                                    gapBefore='textLimit')),
            ('both', 'the same failure twice', s(lame), s(lame),
             fe('y', 'notCompared', gapBefore='textLimit', gapAfter='textLimit')),
            ('null-type', 'a struct field with a null type', s(y), s(F('y', typ=ref(declined='nullReference'))),
             fe('y', 'notCompared', before='let y: Swift.Int', gapAfter='nullReference')),
            ('no-type', 'a struct field without a type and without a reason', s(y), s(F('y')),
             fe('y', 'notCompared', before='let y: Swift.Int', gapAfter='noText'))):
        type_pair('field-gap-' + name, '§6', why, before, after, 'notCompared', fields=[entry])
    changed('field-changed-and-gap', 'changed wins over notCompared', s(x, y), s(F('x', 'Swift.Bool'), lame),
            fe('x', 'changed', 'let x: Swift.Int', 'let x: Swift.Bool'),
            fe('y', 'notCompared', before='let y: Swift.Int', gapAfter='textLimit'))

    gathered('fields-by-name-gaps', '§6')
    gather()
    flagged = F('x', 'Swift.Int', declined='fieldFlags')
    gap = lambda **k: [gp('fieldList', **k)]
    type_pair('position-field-declined-after', '§6', 'a field with declined: by position, no entries, no order',
              s(x, y), s(F('z', 'Swift.Int'), flagged), 'notCompared', gaps=gap(after='fieldFlags'))
    type_pair('position-field-declined-both', '§6', 'the same failure twice', s(flagged), s(flagged),
              'notCompared', gaps=gap(before='fieldFlags', after='fieldFlags'))
    type_pair('position-own-reason-before-type', '§6', 'the field\'s own declined, else the type\'s',
              s(F('x', typ=ref(declined='textLimit'), declined='fieldFlags')), s(x), 'notCompared',
              gaps=gap(before='fieldFlags'))
    type_pair('position-first-reason', '§6', 'the first field with a gap, in stored order',
              s(F('a', typ=ref(declined='textLimit')), F('b', 'Swift.Int', declined='fieldFlags')), s(x),
              'notCompared', gaps=gap(before='textLimit'))

    int_x = 'let x: Swift.Int'
    type_pair('position-repeated-names-equal', '§6', 'equal lists by position: unchanged', s(x, x), s(x, x))
    type_pair('position-repeated-names-before', '§6', 'a name twice on one side: fieldList, no entries', s(x, x),
              s(x), 'changed', changes=[ch('fieldList', [int_x, int_x], [int_x])])
    type_pair('position-repeated-names-after', '§6', 'a new name shows in the list alone', s(x),
              s(y, x, x), 'changed',
              changes=[ch('fieldList', [int_x], ['let y: Swift.Int', int_x, int_x])])
    type_pair('position-repeated-names-reordered', '§6', 'no fieldOrder by position',
              s(x, y, y), s(y, y, x), 'changed',
              changes=[ch('fieldList', [int_x, 'let y: Swift.Int', 'let y: Swift.Int'],
                          ['let y: Swift.Int', 'let y: Swift.Int', int_x])])
    type_pair('position-list-to-none', '§5, §6', 'an empty list is none', s(x, x), s(), 'changed',
              changes=[ch('fieldList', before=[int_x, int_x])])

    gathered('fields-by-position', '§6')
    gather()
    n_int, n_string = F(None, 'Swift.Int'), F(None, 'Swift.String')
    blank_int, blank_string = 'let _: Swift.Int', 'let _: Swift.String'
    names = lambda **k: [gp('fieldNames', **k)]
    type_pair('nameless-both', '§6', 'fieldNames is a gap on each side that lacks a name', s(n_int, n_string),
              s(n_int, n_string), 'notCompared', gaps=names(before='noName', after='noName'))
    type_pair('nameless-after', '§6', 'NAME is _ on both sides, so the names are no change', s(x, y),
              s(n_int, n_int), 'notCompared', gaps=names(after='noName'))
    type_pair('nameless-before', '§6', 'the same with the sides exchanged', s(n_int, n_int), s(x, y),
              'notCompared', gaps=names(before='noName'))
    type_pair('nameless-one-field', '§6', 'one field without a name blanks every name', s(x, n_string),
              s(F('w', 'Swift.Int'), F('v', 'Swift.String')), 'notCompared', gaps=names(before='noName'))
    for name, why, after, texts in (
            ('retyped', 'the types', (n_int, n_int), [blank_int, blank_int]),
            ('reordered', 'the order', (n_string, n_int), [blank_string, blank_int]),
            ('fewer', 'the number', (n_int,), [blank_int]),
            ('var', 'var and let', (n_int, F(None, 'Swift.String', var=True)),
             [blank_int, 'var _: Swift.String'])):
        type_pair('nameless-' + name, '§6', 'fieldList still shows ' + why, s(x, F('y', 'Swift.String')),
                  s(*after), 'changed', changes=[ch('fieldList', [blank_int, blank_string], texts)],
                  gaps=names(after='noName'))
    type_pair('nameless-enum', '§6', 'case _ with its payload', E('M.S', [F(None, 'Swift.Int'), F(None)]),
              E('M.S', [F('a', 'Swift.Bool'), F('b')]), 'changed',
              changes=[ch('fieldList', ['case _(Swift.Int)', 'case _'], ['case _(Swift.Bool)', 'case _'])],
              gaps=names(before='noName'))
    type_pair('nameless-with-type-gap', '§6, §7', 'both facets, fieldNames first',
              s(F(None, typ=ref(declined='textLimit'))), s(x), 'notCompared',
              gaps=[gp('fieldNames', before='noName'), gp('fieldList', before='textLimit')])
    type_pair('nameless-name-declined', '§6', 'a name that is no C string: declined and no name',
              s(x), s(F(None, 'Swift.Int', declined='invalidText')), 'notCompared',
              gaps=[gp('fieldNames', after='noName'), gp('fieldList', after='invalidText')])

    gathered('fields-without-names', '§6')
    imported = '__C.Choice'

    def bare(name=imported, **extra):
        return E(name, meta='absent', payloadCases=0, emptyCases=2, **extra)

    one = tot('type', 1, 1, unchanged=1)
    case('imported-absent-both', '§6', 'an imported enum never has fields: nothing to compare',
         doc([bare()]), doc([bare()]), rows(), one)
    case('imported-absent-both-other-change', '§6', 'no fields gap beside the change', doc([bare()]),
         doc([bare(private=True)]), rows(tr(imported, 'changed', changes=[ch('private', False, True)])),
         tot('type', 1, 1, changed=1), ['/rows/0/gaps', None])
    both = [gp('fields', 'absent', 'absent')]
    for name, why, key, one_md, two_md in (
            ('not-imported', 'the name does not begin __C.', 'M.Choice', True, True),
            ('before-without-section', 'both sides need __swift5_fieldmd', imported, False, True),
            ('after-without-section', 'both sides need __swift5_fieldmd', imported, True, False),
            ('neither-with-section', 'both sides need __swift5_fieldmd', imported, False, False)):
        case('imported-exception-' + name, '§6', why, doc([bare(key)], fieldmd=one_md),
             doc([bare(key)], fieldmd=two_md), rows(tr(key, 'notCompared', gaps=both)),
             tot('type', 1, 1, notCompared=1))
    case('imported-exception-declined', '§6', 'absent on both sides, not merely unread', doc([bare()]),
         doc([T(imported, kind='enum', meta='declined:unmappedAddress', payloadCases=0, emptyCases=2)]),
         rows(tr(imported, 'notCompared', gaps=[gp('fields', 'absent', 'declined:unmappedAddress')])))
    case('imported-exception-one-read', '§6', 'absent on one side only', doc([bare()]),
         doc([E(imported, [F('a'), F('b')])]),
         rows(tr(imported, 'notCompared', gaps=[gp('fields', before='absent')])),
         tot('type', 1, 1, notCompared=1))
    group = T('__C.Font', kind='class', meta='absent')
    case('imported-absent-both-class', '§6', 'an imported class never has fields', doc([group]), doc([group]),
         rows(), one)
    point = T('__C.Point', meta='absent')
    case('imported-exception-struct', '§6', 'an imported struct has fields where they are recorded: nothing is '
         'known of them here', doc([point]), doc([point]), rows(tr('__C.Point', 'notCompared', gaps=both)),
         tot('type', 1, 1, notCompared=1))
    case('imported-exception-struct-twice', '§4, §6', 'nor when two have the name', doc([point, point]),
         doc([point, point]), rows(tr('__C.Point', 'ambiguous', 2, 2)),
         tot('type', 2, 2, ambiguousBefore=2, ambiguousAfter=2))
    case('imported-exception-struct-and-enum', '§6', 'on both sides', doc([point]),
         doc([bare('__C.Point')]), rows(tr('__C.Point', 'changed', changes=[
             ch('kind', 'struct', 'enum'), ch('payloadCases', None, 0), ch('emptyCases', None, 2)], gaps=both)),
         tot('type', 1, 1, changed=1))


def field_order():
    a, b, c = F('a', 'Swift.Int'), F('b', 'Swift.Int'), F('c', 'Swift.Int')

    def s(*entries):
        return T('M.S', entries)

    def order(old, new):
        return [ch('fieldOrder', old, new)]

    gather()
    type_pair('order-struct-reordered', '§6', 'the names both sides have, in stored order', s(a, b, c),
              s(c, a, b), 'changed', changes=order(['a', 'b', 'c'], ['c', 'a', 'b']))
    type_pair('order-common-names-only', '§6', 'added and removed names are not in the list',
              s(F('old', 'Swift.Int'), a, b), s(b, F('new', 'Swift.Int'), a), 'changed',
              changes=order(['a', 'b'], ['b', 'a']),
              fields=[fe('new', 'added', after='let new: Swift.Int'),
                      fe('old', 'removed', before='let old: Swift.Int')])
    type_pair('order-kept-around-removal', '§6', 'the order of the common names is the same', s(a, b, c), s(a, c),
              'changed', fields=[fe('b', 'removed', before='let b: Swift.Int')])
    type_pair('order-moved-and-retyped', '§6', 'both are reported', s(a, b), s(F('b', 'Swift.Bool'), a),
              'changed', changes=order(['a', 'b'], ['b', 'a']),
              fields=[fe('b', 'changed', 'let b: Swift.Int', 'let b: Swift.Bool')])
    type_pair('order-with-gapped-field', '§6', 'a field with a gap still has its name and place', s(a, b),
              s(F('b', typ=ref(declined='textLimit')), a), 'changed', changes=order(['a', 'b'], ['b', 'a']),
              fields=[fe('b', 'notCompared', before='let b: Swift.Int', gapAfter='textLimit')])

    gathered('field-order-struct', '§6')
    gather()
    def e(*entries):
        return E('M.S', entries)

    p, q = F('p', 'Swift.Int'), F('q', 'Swift.Int')
    m, n = F('m'), F('n')
    type_pair('order-enum-empty-cases', '§6', 'cases without a payload changed places', e(m, n), e(n, m),
              'changed', changes=order(['m', 'n'], ['n', 'm']))
    type_pair('order-enum-payload-cases', '§6', 'cases with a payload changed places', e(p, q, m), e(q, p, m),
              'changed', changes=order(['p', 'q', 'm'], ['q', 'p', 'm']))
    type_pair('order-enum-both-groups', '§6', 'first the payload cases, then the others', e(q, p, n, m),
              e(p, q, m, n), 'changed', changes=order(['q', 'p', 'n', 'm'], ['p', 'q', 'm', 'n']))
    type_pair('order-enum-case-moves-group', '§6', 'n has a payload on one side only and is left out of the order',
              e(p, m, n), e(p, F('n', 'Swift.Int'), m), 'changed',
              changes=[ch('payloadCases', 1, 2), ch('emptyCases', 2, 1)],
              fields=[fe('n', 'changed', 'case n', 'case n(Swift.Int)')])
    type_pair('order-enum-case-loses-payload', '§6', 'q is left out, so the order of the others did not change',
              e(p, q, m), e(p, m, F('q')), 'changed',
              changes=[ch('payloadCases', 2, 1), ch('emptyCases', 1, 2)],
              fields=[fe('q', 'changed', 'case q(Swift.Int)', 'case q')])
    gathered('field-order-enum', '§6')


# ---------------------------------------------------------------------------- order and bytes

def ordering():
    def removed(name, why, keys, expected_order):
        case(name, '§2, §7', why, doc([T(k) for k in keys]), doc(),
             rows(*[tr(k, 'removed', 1, 0) for k in expected_order]),
             tot('type', len(keys), 0, removed=len(keys)))

    removed('rows-upper-case-first', 'keys are ordered by bytes, not by a collation', ['M.b', 'M.a', 'M.B'],
            ['M.B', 'M.a', 'M.b'])
    removed('rows-after-non-ascii', 'bytes of UTF-8: z is below e with acute', ['M.\u00e9a', 'M.za', 'M.ea'],
            ['M.ea', 'M.za', 'M.\u00e9a'])
    removed('rows-beyond-bmp', 'UTF-8 order, not UTF-16: U+FF21 is below U+1F600', ['M.\U0001F600', 'M.\uff21'],
            ['M.\uff21', 'M.\U0001F600'])
    removed('rows-prefix', 'a key that is a prefix comes first', ['M.ab', 'M.a.b', 'M.a'], ['M.a', 'M.a.b', 'M.ab'])

    case('rows-conformance-part-by-part', '§7', 'the first part decides before the second is looked at',
         doc(conformances=[C('M.A B', 'M.C'), C('M.A', 'M.Z'), C('M.A', 'M.Y')]), doc(),
         rows(cr('M.A', 'M.Y', 'removed', 1, 0), cr('M.A', 'M.Z', 'removed', 1, 0),
              cr('M.A B', 'M.C', 'removed', 1, 0)), tot('conformance', 3, 0, removed=3))
    case('rows-associated-part-by-part', '§7', 'conforming, then protocol, then name',
         doc(associated=[A('M.A B', 'M.P', W('A', 'Swift.Int')), A('M.A', 'M.Q R', W('A', 'Swift.Int')),
                         A('M.A', 'M.Q', W('b', 'Swift.Int'), W('a', 'Swift.Int'))]), doc(),
         rows(ar('M.A', 'M.Q', 'a', 'removed', 1, 0), ar('M.A', 'M.Q', 'b', 'removed', 1, 0),
              ar('M.A', 'M.Q R', 'A', 'removed', 1, 0), ar('M.A B', 'M.P', 'A', 'removed', 1, 0)),
         tot('associatedType', 4, 0, removed=4))
    case('rows-by-item', '§3, §7', 'items in the order of §3, whatever the keys and dispositions',
         doc([T('M.z')], [P('M.y')], [C('M.x', 'M.P')], [A('M.b', 'M.P', W('E', 'Swift.Int'))], [L('M.a')]),
         doc(),
         rows(tr('M.z', 'removed', 1, 0), pr('M.y', 'removed', 1, 0), cr('M.x', 'M.P', 'removed', 1, 0),
              ar('M.b', 'M.P', 'E', 'removed', 1, 0), lr('M.a', 'removed', 1, 0)),
         tot('type', 1, 0, removed=1), tot('protocol', 1, 0, removed=1), tot('conformance', 1, 0, removed=1),
         tot('associatedType', 1, 0, removed=1), tot('layout', 1, 0, removed=1))
    case('rows-mixed-dispositions', '§7', 'one order for all dispositions of an item',
         doc([T('M.d'), T('M.b'), T('M.c')]), doc([T('M.a'), T('M.c', private=True), T('M.d')]),
         rows(tr('M.a', 'added', 0, 1), tr('M.b', 'removed', 1, 0),
              tr('M.c', 'changed', changes=[ch('private', False, True)])),
         tot('type', 3, 3, unchanged=1, changed=1, added=1, removed=1))

    gather()
    names = ['\U0001F600', 'ab', '\uff21', '\u00e9', 'b', 'a', 'z', 'B']
    ordered = ['B', 'a', 'ab', 'b', 'z', '\u00e9', '\uff21', '\U0001F600']
    type_pair('fields-ordered-by-bytes', '§7', 'fields are ordered by the bytes of the name, not as stored',
              T('M.S'), T('M.S', [F(n, 'Swift.Int') for n in names]), 'changed',
              fields=[fe(n, 'added', after='let %s: Swift.Int' % n) for n in ordered])
    type_pair('fields-ordered-across-dispositions', '§7', 'added, removed and changed share one order',
              T('M.S', [F('c', 'Swift.Int'), F('b', 'Swift.Int')]),
              T('M.S', [F('c', 'Swift.Bool'), F('a', 'Swift.Int')]), 'changed',
              fields=[fe('a', 'added', after='let a: Swift.Int'), fe('b', 'removed', before='let b: Swift.Int'),
                      fe('c', 'changed', 'let c: Swift.Int', 'let c: Swift.Bool')])
    type_pair('order-list-is-stored-order', '§6', 'fieldOrder lists names as stored, not sorted',
              T('M.S', [F('z', 'Swift.Int'), F('\u00e9', 'Swift.Int'), F('a', 'Swift.Int')]),
              T('M.S', [F('\u00e9', 'Swift.Int'), F('z', 'Swift.Int'), F('a', 'Swift.Int')]), 'changed',
              changes=[ch('fieldOrder', ['z', '\u00e9', 'a'], ['\u00e9', 'z', 'a'])])

    gathered('fields-order-by-bytes', '§6, §7')
    one, two = '\u00e9', 'e\u0301'  # one character, precomposed and combining

    case('equivalent-type-names', '§2', 'two spellings of one name are two names',
         doc([T('M.' + one)]), doc([T('M.' + two)]),
         rows(tr('M.' + two, 'added', 0, 1), tr('M.' + one, 'removed', 1, 0)),
         tot('type', 1, 1, added=1, removed=1))
    case('equivalent-type-added', '§2', 'the second spelling is a second key, not a second item of the first',
         doc([T('M.' + one)]), doc([T('M.' + one), T('M.' + two)]), rows(tr('M.' + two, 'added', 0, 1)),
         tot('type', 1, 2, unchanged=1, added=1))
    gather()
    type_pair('equivalent-field-names', '§2, §6', 'two field names, matched by bytes',
              T('M.S', [F(one, 'Swift.Int')]), T('M.S', [F(two, 'Swift.Int')]), 'changed',
              fields=[fe(two, 'added', after='let %s: Swift.Int' % two),
                      fe(one, 'removed', before='let %s: Swift.Int' % one)])
    type_pair('equivalent-fields-not-repeated', '§2, §6', 'they are not one name twice: matched by name',
              T('M.S', [F(one, 'Swift.Int'), F(two, 'Swift.Int')]),
              T('M.S', [F(one, 'Swift.Bool'), F(two, 'Swift.Int')]), 'changed',
              fields=[fe(one, 'changed', 'let %s: Swift.Int' % one, 'let %s: Swift.Bool' % one)])
    type_pair('equivalent-type-texts', '§2', 'two texts that differ in bytes are two values',
              K('M.S', superclass=ref('M.' + one)), K('M.S', superclass=ref('M.' + two)), 'changed',
              changes=[ch('superclass', 'M.' + one, 'M.' + two)])
    gathered('equivalent-strings-in-a-type', '§2, §6')
    case('equivalent-conformance-labels', '§2, §3', 'labels are matched by bytes',
         doc(conformances=[C('M.' + one, 'M.P')]), doc(conformances=[C('M.' + two, 'M.P')]),
         rows(cr('M.' + two, 'M.P', 'added', 0, 1), cr('M.' + one, 'M.P', 'removed', 1, 0)),
         tot('conformance', 1, 1, added=1, removed=1))
    case('equivalent-contents', '§2, §4', 'contents of one key are compared by bytes',
         doc([T('M.P', [F('x', 'M.' + one)]), T('M.P')]), doc([T('M.P', [F('x', 'M.' + two)]), T('M.P')]),
         rows(tr('M.P', 'ambiguous', 2, 2)))
    type_pair('escaped-characters', '§7', 'quotes, backslashes and control characters come back as they were',
              T('M.S'), T('M.S', [F('a"\\\n\x7f', 'Swift.Int')]), 'changed',
              fields=[fe('a"\\\n\x7f', 'added', after='let a"\\\n\x7f: Swift.Int')])


# ---------------------------------------------------------------------------- accounting and identity

def accounting():
    x = F('x', 'Swift.Int')
    unread = 'declined:unmappedAddress'
    nameless = {'declined': 'typeReferenceKind:3'}
    before = doc([T('M.U', [x]), T('M.Ch', [x]), T('M.NC', meta=unread), T('M.Rm'), T('M.Am'),
                  T('M.Am', private=True)],
                 [P('M.PA'), P('M.PB')], [C('M.U', 'M.PA'), C(nameless, 'M.PA')], (), [L('M.U')],
                 lost={'__swift5_protos': {'nullReference': 1}})
    after = doc([T('M.Ad'), T('M.Am'), T('M.NC', meta=unread), T('M.Ch', [F('x', 'Swift.Bool')]), T('M.U', [x])],
                [P('M.PC'), P('M.PA')], [C('M.U', 'M.PA')], [A('M.U', 'M.PA', dict(W(None, 'Swift.Int'), declined='emptyName'))],
                [L('M.U', size=16)], lost={'__swift5_protos': {'nullReference': 1}})
    gaps = [gp('fields', unread, unread)]
    case('accounting-every-disposition', '§7, §8.7', 'the sums hold with every disposition in one document',
         before, after,
         rows(tr('M.Ad', 'added', 0, 1), tr('M.Am', 'ambiguous', 2, 1),
              tr('M.Ch', 'changed', fields=[fe('x', 'changed', 'let x: Swift.Int', 'let x: Swift.Bool')]),
              tr('M.NC', 'notCompared', gaps=gaps), tr('M.Rm', 'removed', 1, 0),
              pr('M.PB', 'unobserved', 1, 0), pr('M.PC', 'unobserved', 0, 1),
              lr('M.U', 'changed', changes=[ch('size', 8, 16)])),
         tot('type', 6, 5, unchanged=1, changed=1, notCompared=1, added=1, removed=1, ambiguousBefore=2,
             ambiguousAfter=1),
         tot('protocol', 2, 2, unchanged=1, unobservedBefore=1, unobservedAfter=1),
         tot('conformance', 2, 1, unchanged=1, unkeyedBefore=1),
         tot('associatedType', 0, 1, unkeyedAfter=1), tot('layout', 1, 1, changed=1),
         complete('before', complete_without('protocol', 'conformance')),
         complete('after', complete_without('protocol', 'associatedType')))
    rich = doc([T('M.U', [x]), T('M.NC', meta='absent'), T('M.Am'), T('M.Am', private=True),
                T('M.Gap', [F('x', 'Swift.Int', declined='fieldFlags')]),
                T('M.Gap', [F('x', 'Swift.Int', declined='fieldFlags')])],
               [P('M.P', [R('method')])], [C(nameless, 'M.P'), C('M.U', 'M.P')],
               [A('M.U', 'M.P', W('E', 'Swift.Int'))], [L('M.U')])
    same('identity', '§8.5', 'a document against itself: no changed, added, removed or unobserved row', rich,
         rows(tr('M.Gap', 'ambiguous', 2, 2), tr('M.NC', 'notCompared', gaps=[gp('fields', 'absent', 'absent')])),
         tot('type', 6, 6, unchanged=3, notCompared=1, ambiguousBefore=2, ambiguousAfter=2),
         tot('protocol', 1, 1, unchanged=1), tot('conformance', 2, 2, unchanged=1, unkeyedBefore=1,
                                                 unkeyedAfter=1),
         tot('associatedType', 1, 1, unchanged=1), tot('layout', 1, 1, unchanged=1))


def main():
    for part in (step_two, step_three, step_four, shape_of_result, presence, keys, ambiguity, type_facets,
                 protocol_facets, conformance_facets, other_facets, fields, field_order, ordering, accounting):
        part()
    names = [entry['name'] for entry in CASES]
    assert len(names) == len(set(names)), sorted(n for n in names if names.count(n) > 1)
    lines = [json.dumps(entry, sort_keys=True, separators=(',', ':')) for entry in CASES]
    out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cases.json')
    with open(out, 'w', encoding='ascii', newline='\n') as handle:
        handle.write('{"cases":[\n' + ',\n'.join(lines)
                     + '\n],"kind":"airs.swift-metadata-comparison-cases","schemaVersion":1}\n')
    print(len(CASES), 'cases')


if __name__ == '__main__':
    main()
