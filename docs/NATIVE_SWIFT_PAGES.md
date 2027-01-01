# The Swift pages of the application

Four pages in the sidebar section **Swift** read one file: **Types**, **Functions & Calls**,
**Views & Buttons** and **Constants & Text**. The file is opened once and read as data; it is
never run. Each page shows the document of one reader and adds no reading of its own. Types has
[its own page](NATIVE_SWIFT_TYPES.md). Swift Error Flow uses another engine and is described in
[Swift error flow](SWIFT_ERROR_FLOW.md).

## Reading

- Opening a file reads its types and its function tables. Views and constants are read when
  their page is opened for the first time.
- Calls are read only with **Read Function Calls**, because a large application can take
  several minutes. The other pages stay usable meanwhile.
- One reading runs at a time. A reading can be cancelled, and nothing of a cancelled one is
  kept.
- A saved report holds types only. The other pages then say that they need the file itself.

## Three grades, never added up

- **Proven** follows from the bytes of the file alone.
- **Likely** is what a row would state under one named assumption. It always stands second,
  under a row that is unknown, and it proves nothing.
- **Unknown** comes with its reason.

Rows that are none of these, such as a call through a function value whose target is open, have
their own words. Every number on a page is a count of the document. The pages form no totals
and no percentages.

## Functions & Calls

The list holds every function that a Swift table names, grouped by type, and the functions with
a call through a register or a table that no table names. A function without a name is shown by
its address. For each such call the page says through which table it goes, which functions it
can reach, whether that list can be incomplete and why, or why the call stays unknown. Direct
calls are not listed. The reading rules are in the
[function map contract](swift/SWIFT_FUNCTION_MAP_CONTRACT.md) and the
[slot call contract](swift/SWIFT_SLOT_CALLS_CONTRACT.md).

## Views & Buttons

For each SwiftUI view, scene or application, the page shows what the type of its `body` holds,
the button actions that its code makes with the function each one runs, its content closures and
its texts. The file does not record which button of the outline runs which action, or which part
of the view shows a text, and the page says so. Arguments and modifiers are not part of a type.
The reading rules are in the [view tree contract](swift/SWIFT_VIEW_TREES_CONTRACT.md).

## Constants & Text

The page lists the texts and records that code or other records reach by address, with the
reason each one is there, what it points to and what points to it. What is unknown, and which
byte ranges no record covers, have lists of their own. The reading rules are in the
[static data contract](swift/SWIFT_STATIC_DATA_CONTRACT.md).
