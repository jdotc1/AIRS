"""Write the reference documents, with and without declarations, in one traversal per image."""
from collections import Counter
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parents[1] / 'scripts'))
import swift_witness_entries_reference as reader


if __name__ == '__main__':
    for source in sorted((ROOT / 'declarations').glob('*.json')):
        image = ROOT.parent / 'swift-slot-calls' / 'images' / (source.stem + '.macho')
        reading = reader.D.Reader(image.read_bytes())
        dispatch = reading.document()
        exports = reader.exports(reading.image)
        supplied = reader.declarations(source.read_bytes(), dispatch['image']['sha256'])
        for suffix, declarations in (('', {}), ('-supplied', supplied)):
            doc = reader.inventory(reading.metadata, dispatch, exports, declarations)
            name = source.stem + suffix
            with (ROOT / 'expected' / (name + '.json')).open('xb') as output:
                output.write(reader.canonical(doc))
            print(name, doc['counts'], dict(Counter(e['basis'] for e in doc['entries'])))
