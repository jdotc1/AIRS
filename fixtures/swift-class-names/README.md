# Class runtime name fixtures

Owned Swift images for §3.5 of the dispatch slots contract: two private classes of one name in two files,
nested and local classes, a public and a private class in a private struct, `@objc(Name)`, a subclass of `NSObject` and a generic class, at `-Onone` and `-O`,
for arm64, arm64e and a target whose pointers are rebase opcodes. The images are never loaded or run.

    python3 -B build.py --output BUILD --install

`truth/NAME.json` holds what the symbols of the unstripped twin say: `classes`, the demangled text of each
class metadata symbol by its address, and `classData`, the names of the class data symbols. `expected/` holds
the reference reader's documents, and `cases.json` changed copies (`edits` are file offsets and bytes) with
the name keys that the class at `type` then has. A name with an extension in it is not read (`nameGrammar`).
