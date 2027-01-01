# Swift metadata comparison: contract

What two builds of a program say about their own Swift types, side by side. The comparison takes two
`airs.swift-metadata` documents ([reader contract](SWIFT_RUNTIME_METADATA_CONTRACT.md), "M" below)
and gives one document that says which types, protocols, conformances, associated types and layouts
differ, and where it cannot tell. It never opens a binary, so two saved documents give the same
answer again.

- Document kind `airs.swift-metadata-comparison`, schema 1, model `swift-metadata-comparison-v1`.

## 1. What a result means

- `changed` says that the two documents hold different values. It says nothing about why, about
  binary or source compatibility, or about behavior.
- `added` and `removed` say that one image lists a name and the other, whose list is complete, does
  not. A renamed type is one of each: the comparison never proposes a pair.
- Equality needs evidence. Two values are equal only when both are complete and their bytes are the
  same. A value that either side could not read is `notCompared`, also when both sides failed in the
  same way.
- Equal means equal text. A text does not tell apart two private types of one name, two types of one
  name declared in functions, or two opaque results with the same parent and number. A change from
  one such type to another is not reported, and two private types of one name, one removed and one
  added, are compared as one.
- What an image does not record cannot be compared. An image without field names, or without field
  metadata, gives fewer answers, and the document shows where.
- An image records an imported type (its name begins `__C.`), its conformances and associated types, and
  a layout only where its own code or metadata needs them. One that is `added` or `removed` can follow
  from a change in another type, or from another optimization mode with the same source.
- Reflection metadata can be left out of one module of an image. §3 says how that is seen. A module
  without it that has no struct, no class and no enum with a payload of its own is not seen, and what is
  missing because of it can be `added` or `removed`.
- Addresses, digests, flags words, the raw bytes of mangled names, metadata accessors, witness
  tables, field offsets and the way in which the runtime initializes a type are not compared: they
  change when nothing in the source did. Field records without a type (`unattachedFields` of M) are
  only counted.

## 2. Input

Each input is checked in these steps, the first that fails refuses the comparison, and all steps of the
before document come first:

1. It has at most 268,435,456 bytes; else `documentLimit`.
2. It is one JSON value in the form of M §12.1: parsing it and writing it again gives the same bytes.
   Its only numbers are decimal integers from 0 to 2^64 - 1, it holds no `null`, no object has a key
   twice, there are at most 24,000,000 values (every object, list, string, number, `true` and `false`,
   without the keys), and none lies inside more than 11 others. Else `invalidDocument`.
3. It is an object with `kind` `airs.swift-metadata`, `schemaVersion` 1, `model`
   `swift-runtime-metadata-v1` or `swift-runtime-metadata-v2` and `pointerModel`
   `swift-metadata-pointer-v1`; else `modelMismatch`. The two inputs may differ in `model`.
4. It is a document that M's reader of that model could have written; else `invalidDocument`. Only a
   v2 document has `contexts`, `contextsDeclined`, `declinedAt` and `declinedAtDeclined`:
   - it has the keys of M §12.2, those marked `!` always, and their values have the types given there;
     addresses fit 64 bits, `flags` and `unrecognizedFlags` 32 bits, other integers 63 bits;
   - `kind` of a type is one of M's three;
   - `types`, `protocols` and `conformances` are strictly ascending by address, `associatedTypes`,
     `builtinLayouts` and `unattachedFields` ascending;
   - each type reference has either a `text` or a `declined`, and `typeReferences` has their counts;
   - these strings, whose values M fixes, are ASCII: `architecture`, `fileType`, `sha256`, `uuid`,
     `minimumOS`, `sdk`, `swiftLanguage`, `encoding`, the `name` of a section, `section`, `kind`
     wherever it stands, `form`, `traits`, `fieldMetadata`, `special`, `layout`, the `protocols` of a
     requirement, `conditionalProtocols`, every address, and `declined`, whether it is one reason, a
     list, or the keys of the counts;
   - no section occurs twice in `sections`; `records` of each is `read` and the counts of `declined`
     together; `read` of each section in the table of §3 is the number of entries that came from it, for
     types those whose `section` it is; the `section` of a type is one of the two that list types; and a
     list with entries, `unattachedFields` with `__swift5_fieldmd` among them, has its section.

v2 is v1 with new keys, and every key of v1 has the same value in v2 for the same image. So the two
compare as they are: only what v1 states is compared, and the new keys are not.

The same image on both sides is allowed, and so are two architectures: nothing that is compared depends
on one.

Strings are compared, sorted and matched by their UTF-8 bytes. Two spellings of one character that
Unicode calls equivalent are two strings.

## 3. Items

| Item | One for each | Key |
| --- | --- | --- |
| `type` | entry of `types` | `name` |
| `protocol` | entry of `protocols` | `name` |
| `conformance` | entry of `conformances` | label of `type`, label of `protocol` |
| `associatedType` | entry of `types` inside an entry of `associatedTypes` | text of `conforming`, text of `protocol`, `name` |
| `layout` | entry of `builtinLayouts` | text of `type` |

The *text* of a type reference is its `text`. The *label* of a reference is its `name`, or its
`symbol` when it has no name. An item for which a part of the key is missing is *unkeyed*. It is
counted and has no row.

A side is *complete* for an item when, on that side, none of the sections below has declined records,
no item of that kind is unkeyed, and `uninterpretedSections` holds no string that ends in `,` and the
name of one of these sections. A section that the image does not have counts as empty, with one
exception. The *reflection metadata* of a side is whole when it has a section `__swift5_fieldmd` and no
type with the `fieldMetadata` `absent` whose name does not begin `__C.` and which is a struct, a class or
an enum with `payloadCases` above 0. (The compiler gives each of these a field description, unless
reflection metadata is off for its module. It gives none to an enum marked `@objc`.) A side whose
reflection metadata is not whole does not show that something is missing from the lists that come with it:
it is not complete for `associatedType` and `layout`, nor for a `type` whose key begins `__C.`; for other
types it can be.

| Item | Sections |
| --- | --- |
| `type` | `__swift5_types`, `__swift5_types2` |
| `protocol` | `__swift5_protos` |
| `conformance` | `__swift5_proto` |
| `associatedType` | `__swift5_assocty` |
| `layout` | `__swift5_builtin` |

## 4. Matching

For each item and key, with *b* items before and *a* items after:

1. *b* = *a* = 1: the two are a pair (§5).
2. One of them is 0: the others are `removed` or `added` when the side without the key is complete,
   else `unobserved`.
3. Otherwise the key is ambiguous: private types of different files can share a name. The *content* of an
   item is the values of all facets of §5.1 to §5.4 except those that §6 defines, and for a type the
   texts of its fields in stored order. An item has a gap when one of these facets or `fields` has one,
   or a field has one or has no name; the exception of §6 holds when it holds for every item with the
   key. When *b* = *a*, no item with the key has a gap, and both sides hold the same
   contents, each the same number of times, all are `unchanged`. Otherwise all are `ambiguous`, and
   nothing more is said about them. The content is made once for each item, and contents are sorted
   or counted: items are never compared one with another.

## 5. Pairs

A pair is compared facet by facet, in the order of the tables below. A facet has a value on each side
or a *gap* with a reason. A value is a string, an integer, true or false, a list of strings, or *none*.
An empty list is none; 0 and false are values. A key that M leaves out because its value is false is
false.

- A gap on either side: the facet is a gap of the row.
- Two different values, also when one of them is none: the facet is a change of the row.

The pair is `changed` when it has a change, or a field that is `added`, `removed` or `changed` (§6);
else `notCompared` when it has a gap, also in a field; else `unchanged`.

"Declined P" below means that the entry's `declined` list holds a part P; the reason is then the
whole string `part:reason`, the first in the list's order when several apply.

### 5.1 Types

| Facet | Value | Gap |
| --- | --- | --- |
| `flags` | none | `unrecognizedFlags`, when the entry has that key |
| `kind` | `kind` | |
| `private` | true or false | |
| `traits` | those of `actor`, `defaultActor`, `noncopyable` and `nonescapable` that `traits` has, in its order | declined `generic` or `trailing` |
| `parameters` | one string for each generic parameter: its `name`, or `#` and its position from 0 when it has none; after `each ` for a pack and `let ` for a value | declined `generic` or `trailing` |
| `requirements` | the `text` of each generic requirement | declined `generic` or `trailing`; else the first requirement without a text |
| `conditionalProtocols` | as in M | declined `generic` or `trailing` |
| `superclass` | the text of `superclass`, or none | the reference has no text |
| `payloadCases`, `emptyCases` | the integer of an enum, none for another kind | |
| `fields` | none | `fieldMetadata`, when it is not `read` on that side; see §6 |
| `fieldNames` | none | §6 |
| `fieldList` | §6 | §6 |
| `fieldOrder` | §6 | |

The other traits of M describe how the compiler built the metadata and are not compared.

### 5.2 Protocols

| Facet | Value | Gap |
| --- | --- | --- |
| `flags` | none | `unrecognizedFlags`, when the entry has that key |
| `private`, `classConstrained`, `resilient` | true or false | |
| `special` | `special`, or none | |
| `requirementSignature` | the `text` of each entry | declined `requirementSignature`; else the first entry without a text |
| `requirements` | one string for each, below | declined `requirementSignature` or `requirements`; else the first entry that has `declined`, `unrecognizedFlags` or a `defaultType` without a text |
| `associatedTypes` | the names in order | declined `requirementSignature`, `requirements` or `associatedTypes` |

The string of a requirement is these words, with one space between them, each only when it applies:
its `kind`; `instance`; `async`; `calleeAllocated`; its `associatedType`; `= ` and the text of
`defaultType`; `default`, when it has a `default`. (`getter instance`, `associatedType Element = Swift.Int`.)
A protocol does not record the names of its methods, so two requirements that changed places can
look the same.

### 5.3 Conformances

| Facet | Value | Gap |
| --- | --- | --- |
| `flags` | none | `unrecognizedFlags`, when the entry has that key |
| `traits` | those of `retroactive` and `conformanceOfProtocol` that `traits` has, in its order | |
| `conditions` | the `text` of each entry | declined `trailing` or `conditions`; else the first entry without a text |
| `globalActor` | its text, or none | declined `trailing`, `conditions`, `witnesses` or `globalActor`; else the reference has no text |
| `retroactiveContext` | its label, or none | declined `trailing`; else the reference has no label |

### 5.4 Associated types and layouts

| Item | Facet | Value | Gap |
| --- | --- | --- | --- |
| `associatedType` | `type` | the text of `type` | the reference has no text |
| `layout` | `size`, `alignment`, `stride`, `extraInhabitants` | the integers | |
| `layout` | `bitwiseTakable` | true or false | |

The reason of a gap that comes from a reference or a type reference is its `declined`. The reason of a
gap that comes from an entry of a list of requirements is its own `declined`; else
`unrecognizedFlags`, when it has that key; else the `declined` of the first of `subject`, `type`,
`protocol` and `defaultType` that has one. Where the document gives no reason, it is `noText`, and for
a label `noName`.

## 6. Fields

Fields are compared only when `fieldMetadata` is `read` on both sides. Otherwise the facet `fields` is
a gap with the state of each side that is not `read`, and nothing else in this section applies. There
is one exception: when the name of the type begins `__C.`, its `kind` is `enum` or `class` on both sides,
`fieldMetadata` is `absent` on both and both have a section `__swift5_fieldmd`, there are no fields to
compare, and `fields` is no gap. (An image never records the fields of an imported enum or class. It
does record those of an imported struct.)

The *text* of a field is, in a struct or class, `let NAME: TYPE`, or `var` when it is `mutable`; in an
enum `case NAME`, with `(TYPE)` after it when it has a type, and `indirect ` in front when it is
`indirect`. `NAME` is `_` for a field without a name. A field with `artificial` has `artificial ` in
front of everything. A field has a gap when it has `declined`, a type without a text, or, in a struct
or class, no type; the reason is its own `declined`, else the type's, else `noText`.

**By name.** When every field of both sides has a name, no field has `declined`, and no name occurs
twice on one side, a field is matched by its name:

- on one side only: `added` or `removed`, also when the field has a gap there; the entry then has the
  reason and no text;
- on both sides, with a gap on either: `notCompared`;
- on both sides, with different texts: `changed`;
- on both sides, with equal texts: no entry.

`fieldOrder` then compares the order of the names that both sides have. Its value is the list of
those names in stored order; when both sides are enums, only of cases that are among the first
`payloadCases` on both sides or on neither, first those and then the others.

**By position.** Otherwise there are no entries for single fields and no `fieldOrder`. The facet
`fieldList` has the texts of all fields in stored order as its value, or a gap with the first reason
of a field. When a field of either side has no name, `NAME` is `_` in every text of both sides, and the
facet `fieldNames` is a gap with the reason `noName` on each side that has such a field. `fieldList`
then still shows a change of the types, their order or number, `var` and `let`, but no new name.

`fieldNames`, `fieldList` and `fieldOrder` have no value and no gap when they do not apply.

## 7. Document

The form is M's (§12.1): one canonical JSON object, the same escapes, one final line feed. Its rule for
leaving out keys applies, with one exception: `before` and `after` of a change are written whenever
the value is not none, also when it is `false`. `schemaVersion` is 1, and `pointerModel` is that of the inputs.

```
document      kind! schemaVersion! model! metadataModel! pointerModel! before! after! totals! rows!
side          image! sections! complete! unattachedFields! metadataModel
totals        type! protocol! conformance! associatedType! layout!
total         before! after! unchanged! changed! notCompared! added! removed! unobservedBefore! unobservedAfter!
              ambiguousBefore! ambiguousAfter! unkeyedBefore! unkeyedAfter!
row           item! key! disposition! before! after! changes gaps fields
change        facet! before after
gap           facet! before after
field         name! disposition! before after gapBefore gapAfter
```

- `metadataModel` of the document is the model of the inputs, the later one when they differ. Only then
  has each side its own `metadataModel`.
- `image` and `sections` of a side are M's, `sections` without `declinedAt`. `complete` lists the items for which the side is
  complete, in the order of §3; `type` is among them when the side is complete for types whose key does
  not begin `__C.`. `unattachedFields` is their number.
- `key` is the list of the parts of the key. `before` and `after` of a row are the numbers of items
  with that key on each side.
- `disposition` of a row is `changed`, `notCompared`, `added`, `removed`, `unobserved` or `ambiguous`. A key
  whose items are all `unchanged` has no row.
- `changes`, `gaps` and `fields` belong to pairs. `before` and `after` of a change are the two values,
  each left out when it is none; of a gap the reasons, each left out when that side has a value.
- An entry of `fields` has the texts of the field, `before`, `after` or both, each left out when the
  field is not on that side or has a gap there; `gapBefore` and `gapAfter` are the reasons.
- `rows` are ordered by item, as in §3, and then by key, part by part. `fields` are ordered by name.

For each item, `before` is the sum of `unchanged`, `changed`, `notCompared`, `removed`, `unobservedBefore`,
`ambiguousBefore` and `unkeyedBefore`, and `after` the same with `added` and the numbers of the other
side.

**Limits.** `rows` has at most 2,000,000 items, which are the rows and the elements of every list inside
them, and at most 134,217,728 bytes in the string values inside them, counted in UTF-8 each time one
is written; keys of objects are not counted. Beyond either the comparison is refused, `documentLimit`.
Both are counted as each row is made, and nothing more is made once one is passed.

## 8. Checks

1. **An owned pair.** One module is built from two versions of its source. The differences between the
   two are listed by hand from the source, before any comparison is run, and the rows must be these
   and no others.
2. **Cases.** Hand-made pairs of documents, one for each rule of this contract, with the expected
   rows.
3. **Two implementations** give the same bytes for every pair of fixtures and every case.
4. **Symmetry.** With the sides exchanged, `added` and `removed`, and everything named before and
   after, change places, and nothing else changes.
5. **Identity.** A document against itself has no `changed`, `added`, `removed` or `unobserved` row.
6. **One source, two builds.** An optimized build, one without field names and one without reflection
   metadata, each against the plain build of the same source, have no `changed`, `added` or `removed` row.
   An optimizer may leave out a private type that nothing uses, and what §1 says of imported types; every
   type of the owned source is used, and it imports none.
7. **Accounting.** The sums of §7 hold.
