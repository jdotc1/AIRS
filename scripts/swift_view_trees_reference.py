#!/usr/bin/env python3
"""Reference reader for the SwiftUI view tree of one ARM64 Mach-O image.

It follows docs/swift/SWIFT_VIEW_TREES_CONTRACT.md, and the parts below name its
sections. Inspected bytes are data: nothing is loaded or executed.
"""
from __future__ import annotations

import argparse
import sys

import swift_function_map_reference as F
import swift_metadata_reference as M

MODEL = 'swift-view-trees-v1'
ROW_LIMIT = 100_000
TYPE_DEPTH_LIMIT = 64
TYPE_TEXT_LIMIT = 4096
MODULES = ('SwiftUI', 'SwiftUICore')
# §3 Bodies: the protocols whose `Body` is read, and the requirement that is their `body`.
BODIES = {'App': '$s7SwiftUI3AppP4body4BodyQzvgTq',
          'View': '$s7SwiftUI4ViewP4body4BodyQzvgTq',
          'Scene': '$s7SwiftUI5SceneP4body4BodyQzvgTq'}
# §5 The table: the generic arguments that are content, and the role of each.
CONTAINERS = {
    'WindowGroup': ((0, 'content'),), 'Window': ((0, 'content'),), 'Settings': ((0, 'content'),),
    'VStack': ((0, 'content'),), 'HStack': ((0, 'content'),), 'ZStack': ((0, 'content'),),
    'LazyVStack': ((0, 'content'),), 'LazyHStack': ((0, 'content'),), 'Group': ((0, 'content'),),
    'ScrollView': ((0, 'content'),), 'Form': ((0, 'content'),), 'NavigationView': ((0, 'content'),),
    'List': ((1, 'content'),), 'NavigationStack': ((1, 'content'),),
    'Section': ((0, 'label'), (1, 'content'), (2, 'label')), 'GroupBox': ((0, 'label'), (1, 'content')),
    'Button': ((0, 'label'),), 'Toggle': ((0, 'label'),), 'Label': ((0, 'label'), (1, 'icon')),
}
SCENES = ('WindowGroup', 'Window', 'Settings')
LEAVES = ('Text', 'Image', 'Spacer', 'Divider', 'Color', 'EmptyView')
TUPLES = ('TupleContent', 'TupleView', '_TupleScene')


class Bodies(M.Reader):
    """M's reader, which also keeps the program of every `Body` type."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.bodies: list[tuple[dict, object]] = []

    def associated_record(self, address: int, count: int) -> dict:
        entry = super().associated_record(address, count)
        for i, item in enumerate(entry['types']):
            if item.get('name') == 'Body':
                node = self.type_ref(self.image.direct(address + 16 + 8 * i + 4))[1]
                self.bodies.append((entry, node))
        return entry


class TooLarge(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def shown(node) -> str:
    try:
        text = node.text()
    except M.Declined as error:
        raise TooLarge(error.reason) from None
    if len(text) > TYPE_TEXT_LIMIT:
        raise TooLarge('typeText')
    return text


def parts_of(node) -> tuple[str | None, str | None, tuple]:
    """(module, name, arguments) of a nominal type; (None, None, ()) of another."""
    data = node.data
    if not isinstance(data, tuple) or not data or data[0] not in ('root', 'level', 'ext'):
        return None, None, ()
    full = shown(M.without_arguments(node))
    module, _, name = full.partition('.')
    return module, name, tuple(node.args or ())


def elements(node) -> list:
    return [part for part in node.parts if not isinstance(part, str)]


class Walk:
    """§4 to §6: the rows of the bodies of one image."""

    def __init__(self, own: dict[str, list[str]], own_bodies: set[str]):
        self.own, self.own_bodies = own, own_bodies
        self.rows: list[dict] = []
        self.orders: dict[tuple, int] = {}

    def add(self, kind: str, parent, role=None, **values) -> int:
        if len(self.rows) >= ROW_LIMIT:
            raise TooLarge('rowLimit')
        row = {'id': len(self.rows), 'kind': kind}
        if parent is not None:
            order = self.orders.get((parent, role), 0)
            self.orders[parent, role] = order + 1
            row.update(parent=parent, role=role, order=order)
        row.update({key: value for key, value in values.items() if value is not None})
        self.rows.append(row)
        return row['id']

    def unknown(self, parent: int, role: str, reason: str = 'notInType') -> None:
        self.add('unknown', parent, role, reason=reason)

    def content(self, node, parent: int, role: str, depth: int, evidence: list) -> None:
        """The nodes that a type puts at one place: a tuple puts its elements there."""
        if depth > TYPE_DEPTH_LIMIT:
            raise TooLarge('typeDepth')
        module, name, args = parts_of(node)
        if module in MODULES and name in TUPLES and len(args) == 1:
            for element in elements(args[0]):
                self.content(element, parent, role, depth + 1, evidence)
            return
        self.node(node, parent, role, depth, evidence)

    def node(self, node, parent: int, role: str, depth: int, evidence: list) -> int:
        """The one row of a type, with what hangs from it. Returns its id."""
        if depth > TYPE_DEPTH_LIMIT:
            raise TooLarge('typeDepth')
        module, name, args = parts_of(node)
        ui = module in MODULES
        if ui and name == 'ModifiedContent' and len(args) == 2:
            target = self.node(args[0], parent, role, depth + 1, evidence)
            modifier = self.add('modifier', target, 'modifier', type=shown(args[1]),
                                descriptor=self.descriptor(args[1]), evidence=evidence)
            self.unknown(modifier, 'arguments')
            return target
        if (ui and name == '_ConditionalContent' and len(args) == 2) or (
                module == 'Swift' and name == 'Optional' and len(args) == 1):
            row = self.add('if', parent, role, type=shown(node), evidence=evidence)
            self.unknown(row, 'condition')
            for argument, side in zip(args, ('then', 'else')):
                self.content(argument, row, side, depth + 1, evidence)
            return row
        if ui and name == 'ForEach' and len(args) == 3:
            row = self.add('foreach', parent, role, type=shown(node), evidence=evidence)
            self.unknown(row, 'count')
            self.content(args[2], row, 'content', depth + 1, evidence)
            return row
        full = None if name is None else '%s.%s' % (module, name)
        own = full in self.own
        kind = 'scene' if ui and name in SCENES else 'view'
        row = self.add(kind, parent, role, type=shown(node), descriptor=self.descriptor(node),
                       substitutions=[shown(a) for a in args] if own and args else None,
                       evidence=evidence)
        self.unknown(row, 'arguments')
        self.unknown(row, 'modifiers')
        if kind == 'scene':
            self.unknown(row, 'closure', 'notProven')
        if own:
            if full not in self.own_bodies:
                self.unknown(row, 'content', 'noBody')
            elif len(self.own[full]) != 1:
                self.unknown(row, 'content', 'sharedName')
            for argument in args:
                self.content(argument, row, 'generic', depth + 1, evidence)
        elif module in MODULES and name in TUPLES:  # a tuple that a modifier is applied to
            self.content(node, row, 'content', depth + 1, evidence)
        elif ui and name in CONTAINERS and all(i < len(args) for i, _ in CONTAINERS[name]):
            for index, part in CONTAINERS[name]:
                inner = parts_of(args[index])
                if not (inner[0] in MODULES and inner[1] == 'EmptyView'):
                    self.content(args[index], row, part, depth + 1, evidence)
        elif ui and name == 'AnyView':
            self.unknown(row, 'content', 'typeErased')
        elif not (ui and name in LEAVES):
            self.unknown(row, 'content', 'unlistedType')
        return row

    def descriptor(self, node) -> str | None:
        module, name, _ = parts_of(node)
        found = self.own.get('%s.%s' % (module, name), ()) if name else ()
        return found[0] if len(found) == 1 else None


def witnesses(data: bytes) -> dict[str, dict[str, str]]:
    """§3: conformance address → requirement symbol → the witness's address."""
    found: dict[str, dict[str, str]] = {}
    for conformance in F.read_image(data).get('conformances', []):
        for key in ('witnesses', 'resilientWitnesses'):
            for entry in conformance.get(key, []):
                symbol = entry.get('requirement', {}).get('symbol')
                if symbol in BODIES.values() and 'function' in entry:
                    found.setdefault(conformance['address'], {})[symbol] = entry['function']
    return found


def read_image(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    data = bytes(data)
    reader = Bodies(data)
    metadata = reader.document()
    own: dict[str, list[str]] = {}
    for entry in metadata.get('types', []):
        if 'name' in entry:
            own.setdefault(entry['name'], []).append(entry['address'])
    code = witnesses(data)
    conformances: dict[tuple[str, str], list[dict]] = {}
    for entry in metadata.get('conformances', []):
        protocol, kind = entry.get('protocol', {}).get('name', ''), entry.get('type', {})
        if 'address' in kind:
            conformances.setdefault((kind['address'], protocol), []).append(entry)

    bodies = []
    for record, node in reader.bodies:
        protocol = record.get('protocol', {}).get('text', '')
        module, _, short = protocol.partition('.')
        if module not in MODULES or short not in BODIES:
            continue
        references = record.get('conforming', {}).get('references', [])
        descriptor = references[0].get('address') if references else None
        bodies.append((short != 'App', int(descriptor or '0', 16), int(record['address'], 16),
                       short, protocol, descriptor, record, node))
    bodies.sort(key=lambda body: body[:3])
    own_bodies = {body[6]['conforming'].get('text', '').partition('<')[0] for body in bodies}

    walk = Walk(own, own_bodies)
    declined = []
    for _, _, _, short, protocol, descriptor, record, node in bodies:
        mark, orders = len(walk.rows), dict(walk.orders)
        try:
            if node is None or descriptor is None:
                raise TooLarge('bodyType')
            witness = None
            found = conformances.get((descriptor, protocol), [])
            if len(found) == 1:
                witness = code.get(found[0]['address'], {}).get(BODIES[short])
            evidence = ['bodyType:' + record['address']]
            root = walk.add('app' if short == 'App' else 'body', None, type=shown_text(record),
                            descriptor=descriptor, address=witness,
                            evidence=evidence + (['witness:' + witness] if witness else []))
            walk.content(node, root, 'body', 0, evidence)
        except TooLarge as error:
            del walk.rows[mark:]
            walk.orders = orders
            declined.append({k: v for k, v in (('descriptor', descriptor), ('record', record['address']),
                                               ('reason', error.reason)) if v})
    counts: dict[str, int] = {}
    for row in walk.rows:
        key = 'unknown:' + row['role'] if row['kind'] == 'unknown' else row['kind']
        counts[key] = counts.get(key, 0) + 1
    image = metadata['image']
    return {'kind': 'airs.swift-view-trees', 'schemaVersion': 1, 'model': MODEL,
            'metadataModel': metadata['model'],
            'image': {key: image[key] for key in ('architecture', 'fileType', 'bytes', 'sha256')},
            'rows': walk.rows, 'declined': declined, 'counts': counts}


def shown_text(record: dict) -> str:
    text = record['conforming'].get('text')
    if text is None or len(text) > TYPE_TEXT_LIMIT:
        raise TooLarge('typeText')
    return text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the SwiftUI view tree of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        output = M.canonical(read_image(M.select_slice(data, options.arch)))
    except M.Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
