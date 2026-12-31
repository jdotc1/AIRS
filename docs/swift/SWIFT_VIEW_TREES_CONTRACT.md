# Swift view trees: reader contract

A SwiftUI `body` returns `some View`, and the image records which type that is, spelled out, also
after `strip`. This reader turns those types into rows. A row states that a type stands at a place in
the static type of a `body`: under which node, in which role and in which order. It never states what
is on the screen: not whether a branch runs, how often a list repeats, what an initializer or a
modifier was given, or that nothing else is there. Whatever the type does not say is a row of kind
`unknown`. Nothing is run, nothing is taken from a symbol of the image's own functions, and nothing is
inferred from names of values or from counting.

- Document kind `airs.swift-view-trees`, schema 1, model `swift-view-trees-v1`.
- It builds on [SWIFT_RUNTIME_METADATA_CONTRACT.md](SWIFT_RUNTIME_METADATA_CONTRACT.md), called M
  here, and on [SWIFT_FUNCTION_MAP_CONTRACT.md](SWIFT_FUNCTION_MAP_CONTRACT.md), called F. An image
  that M or F refuses is refused here with the same code.
- The layouts and names of SwiftUI's types are SwiftUI's own. §5 lists all that this model knows;
  any other type keeps its own name and its content is `unknown`.

## 1. The document

`kind`, `schemaVersion`, `model`, `metadataModel` (M's model), `image` (`architecture`, `fileType`,
`bytes`, `sha256`), `rows`, `declined` and `counts`. Bytes are M §12.1's canonical form. `counts`
gives the number of rows of each kind; `unknown` rows are counted by role, as `unknown:<role>`.

## 2. Rows

`id` (the row's position in `rows`) and `kind`; for every row but a root, `parent` (an `id`), `role`
and `order` (from 0 among the rows of one parent and role). Keys without a value are absent.

| `kind` | States | Other keys |
| --- | --- | --- |
| `app` | the `body` of a type that conforms to `App`; a root | `type`, `descriptor`, `address`, `evidence` |
| `body` | the `body` of a type that conforms to `View` or `Scene`; a root | the same |
| `scene` | `WindowGroup`, `Window` or `Settings` | `type`, `evidence` |
| `view` | a type at a place of the tree | `type`, `descriptor`, `substitutions`, `evidence` |
| `if` | a `_ConditionalContent` or an `Optional`: what may be shown | `type`, `evidence`; children in `then` and `else` |
| `foreach` | a `ForEach`: its content, any number of times | `type`, `evidence` |
| `modifier` | the second argument of a `ModifiedContent` around the parent | `type`, `descriptor`, `evidence` |
| `unknown` | something that may stand there and is not stated | `reason` |

- `type` is M's spelled name, whole. `descriptor` is the address of the type's descriptor when exactly
  one type of the image has that name.
- `address` of a root is the function that the conformance's witness table holds for `body`, when
  exactly one conformance of that protocol has that descriptor and F reads the entry. It is normally
  the protocol witness, not the getter of the source (F §1.6).
- `substitutions` are the types given to the generic parameters of an own view, in order.
- `evidence` is `bodyType:<address of the associated type record>` and, for a root with an `address`,
  `witness:<address>`.
- Roles: `body` (under a root), `content`, `label`, `icon`, `then`, `else`, `modifier`, `generic`
  (the type is given to an own view's generic parameter; whether its `body` shows it is not stated).

Reserved for the next step of this model, without new keys: rows of kind `literal` (`value`,
`address`, `evidence`) and `action` (`address`, `captures`, `evidence`) under a root.

## 3. Bodies

A body is an associated type `Body` of a conformance to `App`, `View` or `Scene` of `SwiftUI` or
`SwiftUICore`, as M reads it. The roots stand in this order: the apps, then the others, each by
descriptor address and record address. An own view used in several places is several `view` rows with
one `descriptor`; its body is listed once, under its own root. A conforming type of another kind of
protocol (a `ViewModifier`) has no root.

## 4. From a type to rows

- A tuple (`TupleContent`, `TupleView`, `_TupleScene`) makes no row: its elements stand at its place.
  Where a modifier is applied to a tuple, the tuple is a `view` row and its elements are its content.
- `ModifiedContent<V, M>` makes the rows of `V` and then one `modifier` row under `V`'s row. The
  innermost modifier has `order` 0.
- `_ConditionalContent<A, B>` is an `if` row with `A` in `then` and `B` in `else`; `Optional<A>` has
  `then` only. A `switch` is nested `if` rows.
- `ForEach<Data, ID, C>` is a `foreach` row with `C` as content.
- Every other type is a `scene` row for the three scene types of §2, else a `view` row.
- A generic parameter of the body's own type (`A`) is a `view` row under that name.

## 5. Types whose arguments are content

| Type | Argument (from 0): role |
| --- | --- |
| `WindowGroup`, `Window`, `Settings`, `VStack`, `HStack`, `ZStack`, `LazyVStack`, `LazyHStack`, `Group`, `ScrollView`, `Form`, `NavigationView` | 0: content |
| `List`, `NavigationStack` | 1: content |
| `Section` | 0: label, 1: content, 2: label |
| `GroupBox` | 0: label, 1: content |
| `Button`, `Toggle` | 0: label |
| `Label` | 0: label, 1: icon |

An argument that is `EmptyView` in one of these places makes no row. `Text`, `Image`, `Spacer`,
`Divider`, `Color` and `EmptyView` have no content. The label rows of `Button`, `Toggle` and `Label`
stand in the type also where the source gave only a string.

## 6. Unknown edges

They are written by this rule, not when something is noticed.

| Parent | `role` | `reason` |
| --- | --- | --- |
| every `view` and `scene` | `arguments`, `modifiers` | `notInType` |
| every `scene` | `closure` | `notProven` |
| every `modifier` | `arguments` | `notInType` |
| every `if` | `condition` | `notInType` |
| every `foreach` | `count` | `notInType` |
| `AnyView` | `content` | `typeErased` |
| a type outside §5 that is not own | `content` | `unlistedType` |
| an own view with no body here | `content` | `noBody` |
| an own type whose name several types of the image have | `content` | `sharedName` |

`modifiers` stands for the modifiers that keep a view's type, such as most of those of `Text` and
`Image`; they leave nothing in the type. The content closure of a scene is code: this step does not
tie one to a scene.

## 7. Declined and limits

A body is declined as a whole, with `record`, `descriptor` when known and `reason`, and has no rows:
`bodyType` (M reads no type or no conforming descriptor), `typeText` (a name longer than 4,096
characters), `typeDepth` (more than 64 levels), `rowLimit` (more than 100,000 rows in the document),
`textLimit` (M §3.1).

## 8. Checks

`tests/test_swift_view_trees_reference.py` reads the images of `fixtures/swift-view-trees` and holds
every row against the truth that the compiler gives for the same sources. A row that the truth does
not have is wrong. What the truth has and no row states is counted apart; with these sources it is one
`font` modifier in each image, which keeps the type of its `Text`. Real applications, library
evolution, more than two scenes and two scenes of one type are not covered.
