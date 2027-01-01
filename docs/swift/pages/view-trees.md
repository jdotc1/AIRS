# SwiftUI view trees

[Contract](../SWIFT_VIEW_TREES_CONTRACT.md) · document `airs.swift-view-trees` · model
`swift-view-trees-v6` · app page **Views & Buttons**

## What it answers

A SwiftUI `body` returns `some View`, and the image records which type that is, also after `strip`.
The document turns those types into a tree of rows: scenes, views, modifiers and branches. From the
code it adds the functions of button actions and scene closures where it can prove them, and literal
strings that the code passes to a few calls.

## Example

```sh
airs-entitlements swift-view-trees --input fixtures/swift-view-trees/images/shelf-o.macho
```

Some rows, shortened:

```json
{"id":0,"kind":"app","type":"Shelf.ShelfApp"}
{"id":5,"kind":"view","parent":1,"role":"content","type":"Shelf.LanternList"}
{"id":6,"kind":"unknown","parent":5,"role":"arguments","reason":"notInType"}
{"id":87,"kind":"action","parent":23,"function":"0x100000e20","captures":"none", …}
{"id":89,"kind":"literal","parent":87,"role":"title","value":"Refill the oil"}
```

## How far to trust it

- A row states that a type stands at a place in the static type of a `body`. It never states what is
  on screen: which branch is shown, how often a list repeats, or what an initializer was given.
- Rows from types carry `evidence` such as `bodyType:<address>` and `witness:<address>`.
- An `action` or `closure` row says that reached code gives this function to an initializer. It does
  not say which node it belongs to, that the call runs or that the result is shown.
- Code is followed through branches and formed addresses, not through calls in a register.
- The known SwiftUI types and initializers are SwiftUI's own and come from a fixed list. The list of
  initializers was generated from one SDK. Other types keep their name and `unknown` content.
- The checks hold every row against the compiler's truth for nine small programs of the project.
  Real applications and library evolution are not covered by those checks.

## What it declines, and how it says so

- What the type or code does not say is a row of kind `unknown` with a role and a reason, such as
  `notInType`, `notProven`, `typeErased`, `unlistedType` or `sharedName`.
- A body that cannot be read is listed in `declined` with a reason (`bodyType`, `typeText`,
  `typeDepth`, `rowLimit`, `textLimit`) and has no rows. No part is cut short.
- Rows from code can be declined as a whole, as `code:` and a reason.
- An image that the metadata or function map reader refuses is refused here in the same way.
- Exit 0: written whole. Exit 2 with a document: something is in `declined`.
