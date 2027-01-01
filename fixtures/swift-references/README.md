# Fixtures of the reference reader

The images of the other Swift fixtures (`../swift-*/images`) are read too, all compiled from sources of
this repository or made by hand. `images/relink-near.macho` and `relink-far.macho` are one object of
`sources/Relink.swift` linked twice, the second time with the bytes of `sources/spacer.c` behind it:
`initialization-near.macho` and `initialization-far.macho` are `sources/Initialization.swift` linked the same
way: metadata that the runtime completes, witness tables and generic patterns. `python3 build.py --output
FOLDER --install` makes them and needs Xcode.

`images/imports-chained.macho` and `imports-opcodes.macho` are `sources/imports.c`, which binds into an array of
the dylib of `sources/provider.c` with an addend and imports one symbol weakly.

`images/resilient-*.macho` are `sources/Resilient.swift` against the same library, for the same four builds.
`images/classes-*.macho` are `sources/Classes.swift` against the resilient `sources/ClassBase.swift`, for
arm64 and arm64e, with and without optimisation; `classes-near` and `classes-far` are its relink pair.

`images/old-pointers.macho` is `sources/OldPointers.swift` for arm64e and macOS 11, whose chained pointer format
is not read.

`images/opaque-*.macho` are `sources/Opaque.swift` (`some` results) for arm64 and arm64e, and `opaque.json` says
where the unstripped builds put their opaque type, anonymous and extension descriptors.

`images/gaps-*.macho` are `sources/Gaps.swift` and `images/gaps-alone-*.macho` are `sources/GapsAlone.swift`:
`some` results that only code refers to, unused ones, extensions and anonymous contexts, for the same four builds.
`gaps.json` says where the unstripped builds put the descriptors, modules included. `python3 build.py --output FOLDER
--gaps --install` makes only these.

`images/coro-*.macho` are `sources/Coro.swift` and `sources/CoroBase.swift` (`yielding` accessors, whose pointers
are 16 bytes), and `coro.json` says where the unstripped builds put their function pointers.

`digests.json` holds the SHA-256 of the reader's document for each image. The checks are in
`../../tests/test_swift_references_reference.py`.
