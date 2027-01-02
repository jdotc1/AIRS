"""The declared shapes in Client.swift and DrawingProtocols.swift, keyed by compiler identities.

The four slice identities are those of the corresponding swift-slot-calls fixtures.
Addresses are requirement and protocol descriptors from the compiler evidence. This
file deliberately has no code addresses, register choices or product reader imports.
"""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DIGESTS = {
    'drawing-o': 'f9b26520cadcb58aeaf319cf106d9b81ea5e0c3f5931ea4f4409e569b7b33d8a',
    'drawing-arm64e': 'fd3076a251c3d5f371aac5f976b7388c07ce16a99a7a6c24ff5b44dda02fc51e',
    'client-o': '7619b0a03d64078f479aea52a3ff769038bd308d813684d3a3de4cc9c003c6a4',
    'client-onone': '33dd7ff8faa80d08d24ba0997dff6f244863d210286b9de18643946b40219e75',
}


def signature(kind='method', takes=0, result='Int', receiver='instance', effects='sync'):
    return dict(kind=kind, parameters=['Int'] * takes, result=result, receiver=receiver, effects=effects)


def property_entries(name):
    return {name + '!getter': signature('getter'), name + '!setter': signature('setter', 1, 'Void'),
            name + '!modify': signature('modifyCoroutine', 0, 'Void')}


DECLARATIONS = {
    'Painter.paint': signature(takes=1),
    **property_entries('Painter.layer'),
    'Painter.blank': signature(result='opaqueSelf', receiver='metatype'),
    'Painter.init!allocator': signature('init', 1, 'opaqueSelf', 'metatype'),
    'Fader.fade': signature(takes=1),
    'Surface.clear': signature(),
    **property_entries('Surface.depth'),
    'Plugin.run': signature(takes=1),
    'Plugin.stop': signature(effects='throws'),
    'Plugin.sync': signature(takes=1, effects='asyncThrows'),
    'Palette.brush!getter': signature('getter', result='opaqueAssociated'),
    'Palette.mix': signature(takes=1),
    'Step.advance': signature(takes=1),
    'Shape.area': signature(),
    'Shape.perimeter': signature(),
    **property_entries('Shape.scale'),
    'Shape.sides!getter': signature('getter', receiver='metatype'),
    'Shape.unit': signature(result='opaqueSelf', receiver='metatype'),
    'Shape.init!allocator': signature('init', 1, 'opaqueSelf', 'metatype'),
    'Solid.volume': signature(takes=1),
    'Named.label': signature(),
    **property_entries('Named.rank'),
    'Container.count!getter': signature('getter'),
    'Container.element': signature(takes=1, result='opaqueAssociated'),
    'Sink.accept': signature(takes=1, result='Void'),
    'Sink.total!getter': signature('getter'),
    'Summary.value': signature(),
    'Visitor.visit': signature(takes=1, result='opaqueAssociated'),
}
DATA = {'base_protocol': 'baseProtocol', 'associated_type': 'associatedType',
        'associated_conformance': 'associatedConformance'}


def declarations(name):
    truth = json.loads((ROOT / 'truth' / (name + '.json')).read_bytes())
    unique = {}
    for table in truth['conformances']:
        if table['protocol'] == 'Error':
            continue  # No owned definition or known index.
        for slot in table['entries']:
            if slot['role'] == 'method':
                shape = DECLARATIONS[slot['requirement']]
            else:
                shape = {'kind': DATA[slot['role']]}
            if table['protocolAddress'] is not None:
                pair = hex(table['protocolAddress']), hex(slot['requirementAddress'])
            else:
                pair = table['protocolSymbol'], slot['requirementSymbol']
            entry = dict(protocol=pair[0], declaration=pair[1], index=slot['index'], **shape)
            if unique.setdefault(pair, entry) != entry:
                raise ValueError('Different declarations at the same key')
    return dict(kind='airs.swift-witness-declarations', schemaVersion=1, sha256=DIGESTS[name],
                requirements=sorted(unique.values(), key=lambda row: (row['protocol'], row['index'])))


if __name__ == '__main__':
    for fixture in DIGESTS:
        document = declarations(fixture)
        with (ROOT / 'declarations' / (fixture + '.json')).open('x', encoding='ascii') as output:
            output.write(json.dumps(document, separators=(',', ':'), sort_keys=True) + '\n')
        print(fixture, len(document['requirements']))
