#!/usr/bin/env python3
"""The reference comparison of two `airs.swift-metadata` documents.

It is the check of the product's comparison and shares no code with it. The parts follow the sections of
docs/swift/SWIFT_METADATA_COMPARISON_CONTRACT.md ("§" below) in order; "M" is the reader contract of the
documents that go in. No binary is ever opened here.
"""
from __future__ import annotations

import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import re
import sys

_spec = importlib.util.spec_from_file_location(
    'swift_metadata_reference', Path(__file__).resolve().with_name('swift_metadata_reference.py'))
_reader = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_reader)

# M §12.1 and §7: the one written form of a document, for the inputs and the result.
canonical = _reader.canonical


class Refusal(Exception):
    """No result: one code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# §2 Input ---------------------------------------------------------------------

DOCUMENT_BYTES = 268_435_456
VALUE_LIMIT = 24_000_000
NESTING_LIMIT = 11

# A string (with the colon after it, when it is a key), a bracket, or a number or word. The closing quote
# is optional so that a string without one is passed over once; the parser refuses it afterwards.
_TOKENS = re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"?:?|[\[\]{}]|[^\[\]{}",:\s]+', re.DOTALL)
_SURROGATE = re.compile(r'[\ud800-\udfff]')
_ADDRESS = re.compile(r'0x(0|[1-9a-f][0-9a-f]{0,15})')

# Step 3: what the document says it is.
MODELS = {'kind': 'airs.swift-metadata', 'schemaVersion': 1,
          'pointerModel': 'swift-metadata-pointer-v1'}
# v2 is v1 with new keys, and every v1 key has the same value in it. Only what v1 states is compared.
METADATA_MODELS = ('swift-runtime-metadata-v1', 'swift-runtime-metadata-v2')

# Step 4: the objects of M §12.2. `key!code` is always there, `key:code` only when it applies.
# `term` is a word or a fixed form of M and is ASCII; `str` is a name or text from the image.
# `int` has 63 bits, `word` 32, `counts` is an object from reason to number, `[x]` a list of x.
_OBJECTS = {
    'document': 'kind!str schemaVersion!int model!str pointerModel!str image!image sections![section] '
                'uninterpretedSections![str] types![type] protocols![protocol] conformances![conformance] '
                'associatedTypes![assocType] builtinLayouts![builtin] unattachedFields![unattached] '
                'typeReferences!typeReferences',
    'image': 'architecture!term fileType!term bytes!int sha256!term uuid:term imageBase!address platform:int '
             'minimumOS:term sdk:term swiftABI:int swiftLanguage:term pointers!pointers',
    'pointers': 'encoding!term formats:[int] importsFormat:int importCount:int',
    'section': 'name!term address!address bytes!int records!int read!int declined:counts',
    'context': 'address!address kind!term flags!word name:str parent:address parentSymbol:str parameters:int '
               'parametersReason:term scopeParameters:int extends:str protocolExtension:bool requirements:int constraints:[str] '
               'mangledName:str discriminator:str discriminatorReason:term',
    'type': 'address!address kind!term name!str module:str private:bool section!term flags!word '
            'unrecognizedFlags:word traits:[term] accessor:address generic:generic superclass:typeRef '
            'fieldMetadata!term fields:[field] payloadCases:int emptyCases:int fieldOffsetVector:int '
            'declined:[term]',
    'generic': 'parameters:[parameter] requirements:[requirement] conditionalProtocols:[term]',
    'parameter': 'name:str kind!term key:bool',
    'requirement': 'kind:term subject:typeRef type:typeRef protocol:reference layout:term protocols:[term] '
                   'key:bool pack:bool value:bool text:str declined:term',
    'field': 'name:str type:typeRef mutable:bool indirect:bool artificial:bool declined:term',
    'typeRef': 'mangled:str references:[reference] text:str declined:term',
    'reference': 'form:term kind:term address:address symbol:str name:str declined:term',
    'protocol': 'address!address name!str module:str private:bool flags!word unrecognizedFlags:word '
                'classConstrained:bool resilient:bool special:term associatedTypes:[str] '
                'requirementSignature:[requirement] requirements:[protocolReq] declined:[term]',
    'protocolReq': 'index!int kind:term instance:bool async:bool calleeAllocated:bool associatedType:str '
                   'defaultType:typeRef default:address unrecognizedFlags:word declined:term',
    'conformance': 'address!address type!reference protocol!reference flags!word unrecognizedFlags:word '
                   'traits:[term] conditions:[requirement] globalActor:typeRef witnessTable:address '
                   'retroactiveContext:reference declined:[term]',
    'assocType': 'address!address conforming!typeRef protocol!typeRef types![associated]',
    'associated': 'name:str type!typeRef declined:term',
    'builtin': 'address!address type!typeRef size!int alignment!int stride!int extraInhabitants!int '
               'bitwiseTakable:bool',
    'unattached': 'address!address kind!term type!typeRef superclass:typeRef fields:[field]',
    'typeReferences': 'total!int read!int declined:counts',
}
def _shapes(table):
    return {name: {key: (code, mark == '!')
                   for key, mark, code in (re.split('([!:])', part) for part in keys.split())}
            for name, keys in table.items()}


OBJECTS = _shapes(_OBJECTS)
# The keys that only v2 has.
V2_OBJECTS = _shapes({**_OBJECTS,
                      'document': _OBJECTS['document'] + ' contexts![context] contextsDeclined:term '
                                                         'declinedAtDeclined:term',
                      'section': _OBJECTS['section'] + ' declinedAt:addresses',
                      'type': _OBJECTS['type'] + ' payloadSizeOffset:int'})


def read_input(data: bytes) -> dict:
    """Steps 1 to 4 for one input, in order."""
    if len(data) > DOCUMENT_BYTES:
        raise Refusal('documentLimit')
    value = parse(data)
    if not isinstance(value, dict) or value.get('model') not in METADATA_MODELS \
            or any(type(value.get(key)) is not type(wanted) or value[key] != wanted
                   for key, wanted in MODELS.items()):
        raise Refusal('modelMismatch')
    check_document(value)
    return value


def parse(data: bytes):
    """Step 2: one JSON value in the form of M §12.1."""
    invalid = Refusal('invalidDocument')
    if not data.isascii():
        raise invalid
    # Values and nesting are counted before anything is built, so that hostile input stays small.
    depth = values = 0
    for match in _TOKENS.finditer(data):
        token = match[0]
        if token in (b']', b'}'):
            depth -= 1
            if depth < 0:
                raise invalid
            continue
        if token.startswith(b'"') and token.endswith(b':'):
            continue  # a key is not a value
        values += 1
        if values > VALUE_LIMIT or depth > NESTING_LIMIT:
            raise invalid
        if token in (b'[', b'{'):
            depth += 1

    def members(pairs):
        result = dict(pairs)
        if len(result) != len(pairs):
            raise ValueError('a key twice')
        return result

    def refuse(_):
        raise ValueError('not a decimal integer')

    try:
        value = json.loads(data.decode('ascii'), object_pairs_hook=members, parse_float=refuse,
                           parse_constant=refuse)
    except (ValueError, RecursionError):
        raise invalid from None
    pending = [value]
    while pending:
        item = pending.pop()
        if item is None or (type(item) is int and not 0 <= item < 1 << 64):
            raise invalid
        # Half of a surrogate pair is no character and has no UTF-8 bytes.
        if type(item) is str and _SURROGATE.search(item):
            raise invalid
        if type(item) is list:
            pending.extend(item)
        if type(item) is dict:
            pending.extend(item)
            pending.extend(item.values())
    if canonical(value) != data:
        raise invalid
    return value


def has_shape(value, code: str, type_refs: list, objects: dict | None = None) -> bool:
    """The keys and value types of M §12.2; every typeRef met is added to `type_refs`."""
    if code.startswith('['):
        return type(value) is list and all(has_shape(item, code[1:-1], type_refs, objects) for item in value)
    if code == 'str':
        return type(value) is str
    if code == 'term':
        return type(value) is str and value.isascii()
    if code == 'bool':
        return type(value) is bool
    if code in ('int', 'word'):
        return type(value) is int and 0 <= value < 1 << (63 if code == 'int' else 32)
    if code == 'address':
        return type(value) is str and _ADDRESS.fullmatch(value) is not None
    if type(value) is not dict:
        return False
    if code == 'counts':
        return all(reason.isascii() and has_shape(count, 'int', type_refs, objects) for reason, count in value.items())
    if code == 'addresses':  # reason to a list of addresses, ascending and each once
        return all(reason.isascii() and type(found) is list and found
                   and all(has_shape(item, 'address', type_refs, objects) for item in found)
                   and all(int(a, 16) < int(b, 16) for a, b in zip(found, found[1:]))
                   for reason, found in value.items())
    keys = (objects or OBJECTS)[code]
    if any(required and key not in value for key, (_, required) in keys.items()):
        return False
    for key, item in value.items():
        if key not in keys:
            return False
        inner, required = keys[key]
        # M leaves out false, empty lists, empty objects and empty strings; zero stays.
        if not required and (item is False or (type(item) in (str, list, dict) and not item)):
            return False
        if not has_shape(item, inner, type_refs, objects):
            return False
    if code == 'typeRef':
        type_refs.append(value)
    return True


def check_document(document: dict) -> None:
    """Step 4: a document that M's reader could have written."""
    invalid = Refusal('invalidDocument')
    type_refs: list[dict] = []
    older = document['model'] == METADATA_MODELS[0]
    if not has_shape(document, 'document', type_refs, OBJECTS if older else V2_OBJECTS):
        raise invalid
    rows = [int(row['address'], 16) for row in document.get('contexts', ())]
    if any(left >= right for left, right in zip(rows, rows[1:])):
        raise invalid
    if any(entry['kind'] not in ('struct', 'enum', 'class') for entry in document['types']):
        raise invalid

    for name, strictly in (('types', True), ('protocols', True), ('conformances', True),
                           ('associatedTypes', False), ('builtinLayouts', False), ('unattachedFields', False)):
        addresses = [int(entry['address'], 16) for entry in document[name]]
        if any(left > right or (strictly and left == right) for left, right in zip(addresses, addresses[1:])):
            raise invalid

    # A typeRef has a text or a reason, never both or neither.
    if any(('text' in ref) == ('declined' in ref) for ref in type_refs):
        raise invalid
    declined = Counter(ref['declined'] for ref in type_refs if 'text' not in ref)
    counted = {'total': len(type_refs), 'read': len(type_refs) - sum(declined.values())}
    if declined:
        counted['declined'] = dict(declined)
    if document['typeReferences'] != counted:
        raise invalid

    names = [section['name'] for section in document['sections']]
    present = set(names)
    if len(present) != len(document['sections']):
        raise invalid
    in_types = Counter(entry['section'] for entry in document['types'])
    came_from = {'__swift5_types': in_types['__swift5_types'],
                 '__swift5_types2': in_types['__swift5_types2'],
                 '__swift5_protos': len(document['protocols']),
                 '__swift5_proto': len(document['conformances']),
                 '__swift5_assocty': len(document['associatedTypes']),
                 '__swift5_builtin': len(document['builtinLayouts'])}
    for section in document['sections']:
        if section['records'] != section['read'] + sum(section.get('declined', {}).values()):
            raise invalid
        if section['name'] in came_from and section['read'] != came_from[section['name']]:
            raise invalid
    # A list with entries has its section. A type names its own, one of the two that list types.
    if any(name not in present or name not in SECTIONS['type'] for name in in_types):
        raise invalid
    for name, section in (('protocols', '__swift5_protos'), ('conformances', '__swift5_proto'),
                          ('associatedTypes', '__swift5_assocty'), ('builtinLayouts', '__swift5_builtin'),
                          ('unattachedFields', '__swift5_fieldmd')):
        if document[name] and section not in present:
            raise invalid


# §3 Items ---------------------------------------------------------------------

ITEMS = ('type', 'protocol', 'conformance', 'associatedType', 'layout')
SECTIONS = {'type': ('__swift5_types', '__swift5_types2'), 'protocol': ('__swift5_protos',),
            'conformance': ('__swift5_proto',), 'associatedType': ('__swift5_assocty',),
            'layout': ('__swift5_builtin',)}


def label(reference: dict):
    return reference.get('name', reference.get('symbol'))


def items_of(document: dict, texts: dict):
    """Each item of a document as (item, key, entry); a missing part of a key is None."""
    for entry in document['types']:
        yield 'type', (entry['name'],), entry
    for entry in document['protocols']:
        yield 'protocol', (entry['name'],), entry
    for entry in document['conformances']:
        yield 'conformance', (label(entry['type']), label(entry['protocol'])), entry
    for record in document['associatedTypes']:
        # Many entries share these two texts: one object each, so that keys match without rereading them.
        conforming, protocol = (texts.setdefault(text, text) for text in
                                (record['conforming'].get('text'), record['protocol'].get('text')))
        for entry in record['types']:
            yield 'associatedType', (conforming, protocol, entry.get('name')), entry
    for entry in document['builtinLayouts']:
        yield 'layout', (entry['type'].get('text'),), entry


class Side:
    """The items of one document by key, and what its lists can show as missing."""

    def __init__(self, document: dict, texts: dict):
        self.document = document
        self.field_metadata = any(section['name'] == '__swift5_fieldmd' for section in document['sections'])
        # §3: reflection metadata is left out module by module.
        self.whole_reflection = self.field_metadata and not any(
            entry['fieldMetadata'] == 'absent' and not entry['name'].startswith('__C.')
            and (entry['kind'] in ('struct', 'class') or entry.get('payloadCases', 0) > 0)
            for entry in document['types'])
        self.keys = {item: {} for item in ITEMS}
        self.count = dict.fromkeys(ITEMS, 0)
        self.unkeyed = dict.fromkeys(ITEMS, 0)
        for item, key, entry in items_of(document, texts):
            self.count[item] += 1
            if None in key:
                self.unkeyed[item] += 1
            else:
                self.keys[item].setdefault(key, []).append(entry)
        declined = {section['name'] for section in document['sections']
                    if sum(section.get('declined', {}).values())}
        uninterpreted = {name.rsplit(',', 1)[1] for name in document['uninterpretedSections'] if ',' in name}
        self.lists_whole = {item: not self.unkeyed[item] and not (declined | uninterpreted) & set(SECTIONS[item])
                            for item in ITEMS}

    def complete(self, item: str, key: tuple = ('',)) -> bool:
        """Whether a name that is not listed here is missing from the image. The default key is not `__C.`."""
        if not self.whole_reflection and (item in ('associatedType', 'layout')
                                        or (item == 'type' and key[0].startswith('__C.'))):
            return False
        return self.lists_whole[item]


# §4 Matching ------------------------------------------------------------------

def match(item: str, key: tuple, before: Side, after: Side):
    """The disposition of one key, and the parts of its row when it is a pair."""
    old, new = before.keys[item].get(key, []), after.keys[item].get(key, [])
    if len(old) == 1 and len(new) == 1:
        return pair(item, key, old[0], new[0], before.field_metadata and after.field_metadata)
    if not new:
        return ('removed' if after.complete(item, key) else 'unobserved'), {}
    if not old:
        return ('added' if before.complete(item, key) else 'unobserved'), {}
    if len(old) == len(new):
        # The exception of §6, for all the items of one imported name.
        no_fields = (item == 'type' and before.field_metadata and after.field_metadata
                     and all(has_no_fields(entry) for entry in old + new))
        contents = [[content(item, entry, no_fields) for entry in side] for side in (old, new)]
        if None not in contents[0] + contents[1] and Counter(contents[0]) == Counter(contents[1]):
            return 'unchanged', {}
    return 'ambiguous', {}


def content(item: str, entry: dict, no_fields: bool):
    """What two items of an ambiguous key are matched by, or None when the item has a gap."""
    facets = facets_of(item, entry)
    if any(reason is not None for _, _, reason in facets):
        return None
    values = tuple(value for _, value, _ in facets)
    if item != 'type':
        return values
    # The facet `fields` is a gap here as in a pair: equality needs evidence (§1).
    if entry['fieldMetadata'] != 'read' and not no_fields:
        return None
    fields = entry.get('fields', [])
    if any('name' not in field or field_gap(entry['kind'], field) is not None for field in fields):
        return None
    return values + (tuple(field_text(entry['kind'], field) for field in fields),)


# §5 Pairs ---------------------------------------------------------------------
# A facet is (name, value, reason): a reason makes it a gap; the value None is *none*.

TYPE_TRAITS = ('actor', 'defaultActor', 'noncopyable', 'nonescapable')
CONFORMANCE_TRAITS = ('retroactive', 'conformanceOfProtocol')


def listed(values):
    """An empty list is none."""
    return tuple(values) or None


def declined_part(entry: dict, *parts: str):
    """The first entry of `declined` for one of these parts, whole."""
    return next((text for text in entry.get('declined', []) if text.split(':', 1)[0] in parts), None)


def requirement_reason(entry: dict) -> str:
    """Why an entry of a list of requirements gives no value."""
    if 'declined' in entry:
        return entry['declined']
    if 'unrecognizedFlags' in entry:
        return 'unrecognizedFlags'
    for part in ('subject', 'type', 'protocol', 'defaultType'):
        if 'declined' in entry.get(part, {}):
            return entry[part]['declined']
    return 'noText'


def first_reason(entries: list, gives_no_value):
    return next((requirement_reason(entry) for entry in entries if gives_no_value(entry)), None)


def text_of(ref):
    """(text, reason) of a type reference; no reference at all is none."""
    if ref is None:
        return None, None
    if 'text' in ref:
        return ref['text'], None
    return None, ref.get('declined', 'noText')


def flags_facet(entry: dict):
    return 'flags', None, 'unrecognizedFlags' if 'unrecognizedFlags' in entry else None


def parameter_text(parameter: dict, position: int) -> str:
    prefix = {'pack': 'each ', 'value': 'let '}.get(parameter['kind'], '')
    return prefix + parameter.get('name', '#%d' % position)


# §5.1 Types (the facets from `fields` on are §6)
def type_facets(entry: dict) -> list:
    generic = entry.get('generic', {})
    requirements = generic.get('requirements', [])
    broken = declined_part(entry, 'generic', 'trailing')
    superclass, superclass_reason = text_of(entry.get('superclass'))
    enum = entry['kind'] == 'enum'
    return [
        flags_facet(entry),
        ('kind', entry['kind'], None),
        ('private', entry.get('private', False), None),
        ('traits', listed(t for t in entry.get('traits', []) if t in TYPE_TRAITS), broken),
        ('parameters', listed(parameter_text(p, i) for i, p in enumerate(generic.get('parameters', []))), broken),
        ('requirements', listed(r.get('text') for r in requirements),
         broken or first_reason(requirements, lambda r: 'text' not in r)),
        ('conditionalProtocols', listed(generic.get('conditionalProtocols', [])), broken),
        ('superclass', superclass, superclass_reason),
        ('payloadCases', entry.get('payloadCases') if enum else None, None),
        ('emptyCases', entry.get('emptyCases') if enum else None, None),
    ]


# §5.2 Protocols
def requirement_string(requirement: dict) -> str:
    default_type = requirement.get('defaultType', {}).get('text')
    words = (requirement.get('kind'),
             'instance' if requirement.get('instance') else None,
             'async' if requirement.get('async') else None,
             'calleeAllocated' if requirement.get('calleeAllocated') else None,
             requirement.get('associatedType'),
             None if default_type is None else '= ' + default_type,
             'default' if 'default' in requirement else None)
    return ' '.join(word for word in words if word is not None)


def protocol_facets(entry: dict) -> list:
    signature = entry.get('requirementSignature', [])
    requirements = entry.get('requirements', [])

    def unread(requirement):
        return ('declined' in requirement or 'unrecognizedFlags' in requirement
                or ('defaultType' in requirement and 'text' not in requirement['defaultType']))

    return [
        flags_facet(entry),
        ('private', entry.get('private', False), None),
        ('classConstrained', entry.get('classConstrained', False), None),
        ('resilient', entry.get('resilient', False), None),
        ('special', entry.get('special'), None),
        ('requirementSignature', listed(r.get('text') for r in signature),
         declined_part(entry, 'requirementSignature') or first_reason(signature, lambda r: 'text' not in r)),
        ('requirements', listed(requirement_string(r) for r in requirements),
         declined_part(entry, 'requirementSignature', 'requirements') or first_reason(requirements, unread)),
        ('associatedTypes', listed(entry.get('associatedTypes', [])),
         declined_part(entry, 'requirementSignature', 'requirements', 'associatedTypes')),
    ]


# §5.3 Conformances
def conformance_facets(entry: dict) -> list:
    conditions = entry.get('conditions', [])
    actor, actor_reason = text_of(entry.get('globalActor'))
    context = entry.get('retroactiveContext')
    context_label = None if context is None else label(context)
    context_reason = None
    if context is not None and context_label is None:
        context_reason = context.get('declined', 'noName')
    return [
        flags_facet(entry),
        ('traits', listed(t for t in entry.get('traits', []) if t in CONFORMANCE_TRAITS), None),
        ('conditions', listed(r.get('text') for r in conditions),
         declined_part(entry, 'trailing', 'conditions') or first_reason(conditions, lambda r: 'text' not in r)),
        ('globalActor', actor,
         declined_part(entry, 'trailing', 'conditions', 'witnesses', 'globalActor') or actor_reason),
        ('retroactiveContext', context_label, declined_part(entry, 'trailing') or context_reason),
    ]


# §5.4 Associated types and layouts
def associated_facets(entry: dict) -> list:
    text, reason = text_of(entry['type'])
    return [('type', text, reason)]


def layout_facets(entry: dict) -> list:
    return ([(name, entry[name], None) for name in ('size', 'alignment', 'stride', 'extraInhabitants')]
            + [('bitwiseTakable', entry.get('bitwiseTakable', False), None)])


FACETS = {'type': type_facets, 'protocol': protocol_facets, 'conformance': conformance_facets,
          'associatedType': associated_facets, 'layout': layout_facets}


def facets_of(item: str, entry: dict) -> list:
    return FACETS[item](entry)


def present(**values) -> dict:
    """The keys that have something to say: None is left out, false and 0 stay (§7)."""
    return {key: list(value) if type(value) is tuple else value
            for key, value in values.items() if value is not None}


def pair(item: str, key: tuple, old: dict, new: dict, both_field_metadata: bool):
    changes, gaps, fields = [], [], []
    for (name, before, before_reason), (_, after, after_reason) in zip(facets_of(item, old), facets_of(item, new)):
        if before_reason is not None or after_reason is not None:
            gaps.append(present(facet=name, before=before_reason, after=after_reason))
        elif before != after:
            changes.append(present(facet=name, before=before, after=after))
    if item == 'type':
        compare_fields(old, new, both_field_metadata, changes, gaps, fields)
    dispositions = {field['disposition'] for field in fields}
    if changes or dispositions & {'added', 'removed', 'changed'}:
        disposition = 'changed'
    elif gaps or 'notCompared' in dispositions:
        disposition = 'notCompared'
    else:
        disposition = 'unchanged'
    return disposition, {name: value for name, value in
                         (('changes', changes), ('gaps', gaps), ('fields', fields)) if value}


# §6 Fields --------------------------------------------------------------------

def field_text(kind: str, field: dict, nameless: bool = False) -> str:
    name = '_' if nameless else field.get('name', '_')
    type_text = field.get('type', {}).get('text', '')
    if kind == 'enum':
        text = 'case ' + name + ('(%s)' % type_text if 'type' in field else '')
        if field.get('indirect'):
            text = 'indirect ' + text
    else:
        text = ('var ' if field.get('mutable') else 'let ') + name + ': ' + type_text
    return 'artificial ' + text if field.get('artificial') else text


def field_gap(kind: str, field: dict):
    if 'declined' in field:
        return field['declined']
    if 'type' in field:
        return text_of(field['type'])[1]
    return None if kind == 'enum' else 'noText'


def matched_by_name(fields: list) -> bool:
    names = [field.get('name') for field in fields]
    return (None not in names and len(set(names)) == len(names)
            and not any('declined' in field for field in fields))


def has_no_fields(entry: dict) -> bool:
    """An imported enum or class, whose fields no image records."""
    return (entry['name'].startswith('__C.') and entry['kind'] in ('enum', 'class')
            and entry['fieldMetadata'] == 'absent')


def compare_fields(old: dict, new: dict, both_field_metadata: bool,
                   changes: list, gaps: list, entries: list) -> None:
    states = (old['fieldMetadata'], new['fieldMetadata'])
    if states != ('read', 'read'):
        if not (both_field_metadata and has_no_fields(old) and has_no_fields(new)):
            before, after = (None if state == 'read' else state for state in states)
            gaps.append(present(facet='fields', before=before, after=after))
        return
    sides = (old.get('fields', []), new.get('fields', []))
    kinds = (old['kind'], new['kind'])
    if all(matched_by_name(fields) for fields in sides):
        fields_by_name(sides, kinds, entries)
        field_order(sides, kinds, (old, new), changes)
    else:
        fields_by_position(sides, kinds, changes, gaps)


def fields_by_name(sides: tuple, kinds: tuple, entries: list) -> None:
    old, new = ({field['name']: field for field in fields} for fields in sides)
    # Code point order of these strings is the order of their UTF-8 bytes (no surrogates, §2).
    for name in sorted(old.keys() | new.keys()):
        texts, reasons = [None, None], [None, None]
        for side, fields in enumerate((old, new)):
            if name in fields:
                reasons[side] = field_gap(kinds[side], fields[name])
                if reasons[side] is None:
                    texts[side] = field_text(kinds[side], fields[name])
        if name not in old:
            disposition = 'added'
        elif name not in new:
            disposition = 'removed'
        elif reasons != [None, None]:
            disposition = 'notCompared'
        elif texts[0] != texts[1]:
            disposition = 'changed'
        else:
            continue
        entries.append(present(name=name, disposition=disposition, before=texts[0], after=texts[1],
                               gapBefore=reasons[0], gapAfter=reasons[1]))


def field_order(sides: tuple, kinds: tuple, types: tuple, changes: list) -> None:
    orders = [[field['name'] for field in fields] for fields in sides]
    shared = set(orders[0]) & set(orders[1])
    if kinds == ('enum', 'enum'):
        # Cases with a payload come first in a descriptor; a case that gained or lost one is not placed.
        first, second = (set(order[:entry.get('payloadCases', 0)]) for order, entry in zip(orders, types))
        groups = (first & second, shared - first - second)
    else:
        groups = (shared,)
    before, after = ([name for group in groups for name in order if name in group] for order in orders)
    if before != after:
        changes.append({'facet': 'fieldOrder', 'before': before, 'after': after})


def fields_by_position(sides: tuple, kinds: tuple, changes: list, gaps: list) -> None:
    unnamed = [any('name' not in field for field in fields) for fields in sides]
    nameless = any(unnamed)
    if nameless:
        gaps.append(present(facet='fieldNames', before='noName' if unnamed[0] else None,
                            after='noName' if unnamed[1] else None))
    before, after = (listed(field_text(kind, field, nameless) for field in fields)
                     for kind, fields in zip(kinds, sides))
    before_reason, after_reason = (next((r for r in (field_gap(kind, field) for field in fields)
                                         if r is not None), None) for kind, fields in zip(kinds, sides))
    if before_reason is not None or after_reason is not None:
        gaps.append(present(facet='fieldList', before=before_reason, after=after_reason))
    elif before != after:
        changes.append(present(facet='fieldList', before=before, after=after))


# §7 Document ------------------------------------------------------------------

ITEM_LIMIT = 2_000_000
STRING_LIMIT = 134_217_728
TOTALS = ('before', 'after', 'unchanged', 'changed', 'notCompared', 'added', 'removed', 'unobservedBefore',
          'unobservedAfter', 'ambiguousBefore', 'ambiguousAfter', 'unkeyedBefore', 'unkeyedAfter')


def measure(value) -> tuple:
    """Elements of lists, and UTF-8 bytes of string values, inside a value."""
    if type(value) is str:
        return 0, len(value.encode('utf-8'))
    if type(value) is list:
        inner, items = value, len(value)
    elif type(value) is dict:
        inner, items = value.values(), 0
    else:
        return 0, 0
    strings = 0
    for part in inner:
        more_items, more_strings = measure(part)
        items, strings = items + more_items, strings + more_strings
    return items, strings


def side_entry(side: Side) -> dict:
    return {'image': side.document['image'], 'sections': side.document['sections'],
            'complete': [item for item in ITEMS if side.complete(item)],
            'unattachedFields': len(side.document['unattachedFields'])}


def comparison(before: Side, after: Side) -> dict:
    totals, rows = {}, []
    items = strings = 0
    for item in ITEMS:
        total = dict.fromkeys(TOTALS, 0)
        total.update(before=before.count[item], after=after.count[item],
                     unkeyedBefore=before.unkeyed[item], unkeyedAfter=after.unkeyed[item])
        totals[item] = total
        # Keys sort part by part; code point order is the order of their UTF-8 bytes.
        for key in sorted(before.keys[item].keys() | after.keys[item].keys()):
            old, new = len(before.keys[item].get(key, [])), len(after.keys[item].get(key, []))
            disposition, parts = match(item, key, before, after)
            if disposition == 'added':
                total['added'] += new
            elif disposition == 'removed':
                total['removed'] += old
            elif disposition in ('unobserved', 'ambiguous'):
                total[disposition + 'Before'] += old
                total[disposition + 'After'] += new
            else:
                total[disposition] += old  # pairs, or as many on each side
            if disposition == 'unchanged':
                continue
            row = {'item': item, 'key': list(key), 'disposition': disposition, 'before': old, 'after': new,
                   **parts}
            more_items, more_strings = measure(row)
            items, strings = items + 1 + more_items, strings + more_strings
            if items > ITEM_LIMIT or strings > STRING_LIMIT:
                raise Refusal('documentLimit')
            rows.append(row)
    models = [side.document['model'] for side in (before, after)]
    sides = [side_entry(before), side_entry(after)]
    if models[0] != models[1]:
        for entry, model in zip(sides, models):
            entry['metadataModel'] = model
    # A section is shown with the keys of v1.
    for entry in sides:
        entry['sections'] = [{k: v for k, v in section.items() if k != 'declinedAt'} for section in entry['sections']]
    return {'kind': 'airs.swift-metadata-comparison', 'schemaVersion': 1,
            'model': 'swift-metadata-comparison-v1', 'metadataModel': max(models),
            'pointerModel': before.document['pointerModel'], 'before': sides[0],
            'after': sides[1], 'totals': totals, 'rows': rows}


def compare(before: bytes, after: bytes) -> dict:
    """The comparison of two documents, or Refusal. All steps of the before document come first."""
    documents = [read_input(bytes(data)) for data in (before, after)]
    texts: dict = {}
    return comparison(*(Side(document, texts) for document in documents))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Compare two Swift metadata documents.')
    parser.add_argument('before')
    parser.add_argument('after')
    options = parser.parse_args(argv)
    try:
        data = []
        for path in (options.before, options.after):
            with open(path, 'rb') as handle:
                data.append(handle.read(DOCUMENT_BYTES + 1))
        output = canonical(compare(*data))
    except Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
