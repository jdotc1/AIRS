# SwiftUI view trees: images and truth

Four small programs of our own, and what the compiler says about their views. The images are data:
nothing here loads or runs them.

| Program | Module | Holds |
| --- | --- | --- |
| `sources/Views.swift` | `Views` | ten small views, one `App` with one `WindowGroup` |
| `sources/Shelf.swift` | `Shelf` | one `App` with a `WindowGroup` and a `Window`, a child view, modifiers in a set order, buttons with a closure and with a function, two equal siblings, `if`/`else`, `ForEach` |
| `sources/Words.swift` | `Words` | literal strings: empty, of 15 and of 16 bytes, not ASCII in both forms, one of two chosen by a condition |
| `sources/Forms.swift` | `Forms` | a scene that is dropped beside the returned ones, a scene held in a property, a content closure given by reference, two modifiers joined into one, an AppKit view, a shape, a sheet and a toolbar, a body with two types by availability, a switch of five cases, a generic view at two types, three scenes of one kind |

`images/` holds the stripped copies, for macOS 27: `arm64` at `-Onone`, `-O` and `-Osize`, and
`arm64e` at `-O`. `manifest.json` states the compiler, the options and the digest of each.

```
python3 build.py --output FOLDER --install
python3 truth.py --build FOLDER
```

## Truth files

`truth/NAME.json` is made from two sources only: the typed syntax tree of the source
(`swiftc -dump-ast -dump-ast-format json`) and the symbols of the unstripped twin. No image byte is
decoded. It states `app` (`type`, `witness`, `body`, `scenes`) and `views` (`type`, `witness`,
`body`, `content`). A scene states `kind`, `title`, `id`, `closure`, `modifiers` and `content`.

A node is a `view`, a `call` (a method or property of the view itself, whose result stands there), an
`if` (`then`, `else`) or a `switch` (`cases`). A view or call states `name`, `literals`, `labels`,
`captures`, `modifiers` (in the order applied), and where the source has them `action`, `children`,
`closure` (of its content) and `labelClosure`. A modifier that holds views (a sheet, a toolbar) has `closure`
and `children` of its own. A scene that comes from a property states `holder`; content given by reference states
`reference` and `forwarder`. A scene that the body drops is not listed.

- An address is that of a function in the twin. `null` means that the twin has no function of that
  name, as when the optimizer puts it inside another one; it does not mean that the source has none.
- `witness` is the function that the witness table gives for `body`; `body` is the getter itself.
- An `action` has the `address` of its closure or function, and for a closure the `forwarder` that
  applies its captured values, when the twin has one.
- Literals are those of the source, as text. They say nothing about what an image holds.
- The tree is the source's. It does not say what is shown at run time.

`truth/symbols/NAME.json` names the functions of the twin, `{address: name}`, so that a test can name the callee of
a call.

Each node also states `type`, the short name of the expression's static type (`AnyView` in a branch limited by
availability), and `generics` for an own generic view, whose entry states `parameters`. Shapes and AppKit views
have entries with no content. `app.dropped` lists the scenes that the body builds and does not return, `passes`
the `[type, label, literal]` given at a node, and `unplaced` those of helper methods, which the compiler may put
into any caller.

## Text rows

`scripts/swift_view_trees_literals.py` reads the literal strings at calls. A text row states that the code passes
this `String` at this call. It does not state that the `String` is shown, or that the call runs.
