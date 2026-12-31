# Native Swift Types workspace

The Swift Types workspace shows what one ARM64 slice records about its own Swift types,
protocols and conformances. It presents one `airs.swift-metadata` document, whose reading
rules are in the [reader contract](swift/SWIFT_RUNTIME_METADATA_CONTRACT.md). The page adds
no reading of its own, gives no verdict and changes no audit result. A selected file is read
as data and never run.

## Opening, saving and exporting

- **Open** takes an application, a framework binary or a library. Of an application it reads
  the main executable. When a file has an arm64 and an arm64e slice, arm64 is read first and
  the Architecture picker reads the other one.
- **Evidence as JSON** writes the document in its canonical form. A saved document opens
  again from this page or with Open Report. Open Report and drag and drop take files up to
  64 MiB, the page's own command up to 256 MiB. Opening checks its form and its limits, and
  refuses lists that no reader writes: out of address order, a descriptor twice, an unknown
  kind of type. It does not read or authenticate the file it was made from, so the page marks
  it "saved evidence".
- **Interface as Swift Text** writes every declaration of the document as one text file. It
  is for reading and comparing. A compiler does not accept it as a module interface.
- An export never replaces an input and never writes inside a selected application or the
  store of inspection projects.

The header counts the parts that could not be read, and the conformances and associated types
that were read and could not be placed with a declaration. **Details** lists them by section
and by record, with the reason for each. It lists size records and field descriptions that
have no declaration apart: a complete image holds such records too, so they are not counted.
The Swift text says at its head how many records of which section could not be read. At its
end it lists the records that are not with any declaration, except the size records and field
descriptions that a complete image holds too: one comment line gives their number.

## Declarations

A declaration is written from the records of one type or protocol: its fields or cases, its
generic parameters and requirements, its superclass, and the conformances and associated
types that the image holds for it.

- A part that was not read is a comment where the part would have stood, with the reason.
  An image that was built without field records says "fields are not recorded", which is not
  the same as a type without fields.
- A conformance with conditions, or one marked retroactive, is written as an extension of its
  own. A type that another image declares appears when this image extends it.
- The source names of generic parameters are not recorded. They are called `A`, `B` and so on,
  and `A1` or `B2` for those of a nested type, as the Swift demangler does.
- Of a protocol's requirements only associated types have a recorded name. The others are
  comments with their number and kind, such as `// [3] getter, instance`.
- An image does not record access levels other than private, computed properties, methods,
  default values, the order between cases with and without a payload, or that an associated
  type is `~Copyable`.

**Names** switches between short and full names. A short name leaves out the type's own
module, `Swift` and `__C`, except where two of them have a type of that name. In a member of a
generic parameter, such as `A.Element`, it also leaves out the path of the protocol when the
document names that protocol; otherwise the full path stays. The result type
of a function that returns `some View` names the function, for example
`<<opaque return type of SwiftUI.View.sheet(isPresented:onDismiss:content:)>>.0`, when its
symbol can be read. Full names are the texts of the document, unchanged.

Names come from the image, so the page, copied text and the Swift text write as an escape such as
`\u{202e}` each character that would break or reorder a line, and each combining mark of a run
after the first 16.

A type longer than 400 characters is cut on the page and the page says so. Copy and the
export always hold all of it.

## View structure

The body of a SwiftUI view, scene, modifier or widget has one type, which the compiler builds
from everything in it. The page turns the recorded type into an outline.

- Containers of SwiftUI are rows with their content below them. The parts of a container that
  has several are named, such as `label` and `destination`.
- `if` and `switch` appear as `if`, `if / else` or `one of N` with every branch. Which one a
  run would show is not known. In `one of N` each row says which `branch` it belongs to, so
  the views that one branch shows together share a number.
- A modifier is written under the view it belongs to, with the name of the function that
  returns its type. Where the type can be returned by either of two functions, both are named,
  for example `.onAppear or .onDisappear`. Any other type keeps its own name.
- A function that another module adds to a SwiftUI protocol is written with that module, such
  as `Kit.help(_:)`. SwiftUI's declarations say nothing about it.
- An argument of a modifier that is a view is a row below it. Every other type argument that
  the recorded type holds is named in parentheses after the modifier. An app's own type counts
  as a view when the image records that it conforms to a view protocol.
- A view that the image declares is a link to its own declaration and outline. When it is
  generic and takes views as arguments, those are rows below it.
- Texts, sizes, colors and the conditions of branches are not part of a type, so no outline
  shows them. A view behind `AnyView` leaves no type to read.

The names of SwiftUI's containers and modifiers come from a table that
`scripts/generate-swiftui-view-names.py` makes from the public interface of the SDK. The table
holds names only. A type that is not in it is shown with its recorded name.

An outline has at most 20,000 rows, and its last row says when there would be more. A title, a
detail, a role or the modifiers of a row that are longer than 400 characters are cut, and end
with `… // N characters`, where N is the full length.

## Limits

The reader refuses a slice above 512 MiB and the page opens saved evidence up to 256 MiB
(Open Report: 64 MiB).
The command `airs-entitlements swift-metadata` writes the same document
([command](ENTITLEMENT_CLI.md)).
