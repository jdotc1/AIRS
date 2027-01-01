# Context table fixtures

Owned, compile-only sources (`sources/`, two files of one module) and the images built from them. The
images are read as data and never loaded or executed. `build.py` needs Xcode and writes `images/`,
`truth/` (the descriptor symbols of each unstripped twin, as `nm` and `swift-demangle` give them) and
`expected/` (the reference reader's documents, which both readers must give). `changed` is `optimized`
with the context kind of `Outer.Inner` set to 9, so that two type records are declined.

`forms` and `forms-debug` are `sources/Forms.swift` built for macOS 12: a private class with a method table
directly under an anonymous context and with a type between, and type strings with several symbolic
references, and two enums whose descriptors state a payload size offset. `forms-accessor` is `forms` with one of those references turned into a reference to a metadata
accessor function; no compiled fixture has a nested one, so the case is a copy with one reference changed.

`cases.py` writes `images/synthetic-contexts.macho` and `cases.json`: rows no compiled source here gives (an
extension on a protocol's `x`, every `parametersReason`, imported parents, the other reasons for no
discriminator), with expected values written by hand, and the item limits at which the later facts are
left out.

`scopes` and `scopes-onone` are `sources/Scopes.swift`: private types in generic scopes. The compiler
allows no type local to a generic function, so those are rows of `synthetic-contexts`. `synthetic-top` is a
context that runs past the address space, and `synthetic-work` 5,000 requirements with long texts, which
the table's work bound leaves out.
