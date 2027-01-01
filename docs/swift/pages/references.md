# Swift references

[Contract](../SWIFT_REFERENCES_CONTRACT.md) · document `airs.swift-references` · model
`swift-references-v2` · no app page

## What it answers

A tool that writes a record of an image again must replace the record's references and copy the
rest. For each record the document says which bytes are references and to what, which are values,
which are zero at run time, which are not read, and whether that account is complete.

## Example

```sh
airs-entitlements swift-references --input fixtures/swift-references/images/classes-o.macho
```

Here 147 of 147 records are complete, with 358 references. A record and a reference, shortened:

```json
{"address":"0x24e0","end":"0x251c","kind":"classDescriptor","alignment":4,"complete":true}

{"record":"0x4018","offset":0,"width":8,"form":"bind",
 "symbol":"OBJC_METACLASS_$__TtCs12_SwiftObject",
 "library":"/usr/lib/swift/libswiftCore.dylib"}
```

A Python reader, `scripts/swift_references_reference.py IMAGE`, also takes `--roots FILE`: records
that the caller knows from its own analysis of the code. The command does not take that option.

## How far to trust it

- `complete` means: the layout is stated, the record's end is known, no byte is unread, every
  reference resolves, every fixup in it has a row, and no other record shares a byte with it.
- It holds against the same versions of the libraries that the image was linked with. `relies` names
  what the values of a record depend on.
- A record marked `root: "gap"` was found between listed descriptors. It assumes that the section
  holds only context descriptors, so it is an inference and not proven.
- A record marked `root: "given"` rests on the caller's list of roots.
- A record that is not listed is unknown, not free of references. A list of complete records is not a
  complete section: `sections` names the ranges that belong to no record.
- The checks compute every reference of a complete record of the fixtures again from its row, and two
  readers must give the same bytes.

## What it declines, and how it says so

- An incomplete record has `reasons`, such as `notRead`, `unresolved`, `overlap`, `observedLayout`,
  `noEnd:<why>` or `fixupsNotRead`.
- When a fixup of the image may be missing, no record is complete and the document has
  `"fixups":"notRead"`. `fixtures/swift-references/images/old-pointers.macho` shows this.
- `gapsDeclined` and `rootsDeclined` list what was not accepted.
- A refused image, or a document over its limits, prints nothing and exits 2. Exit 0 means that the
  document was written, not that every record is complete.
