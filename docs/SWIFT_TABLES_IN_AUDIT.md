# Swift tables beside an audit

A stripped Swift image gives an audit many functions without a name. The image's own
tables still say which of these functions are methods, overrides, protocol witnesses,
default implementations, metadata functions or parts of async functions
([function map contract](swift/SWIFT_FUNCTION_MAP_CONTRACT.md)). The application shows
this beside the findings of an audit. It changes no verdict, coverage, count, export or
comparison, and nothing in the file is loaded or executed.

## When the tables are read

- After **Open Binary or App…**, the application reads them from the file just chosen.
- A report from a file, the library or a batch starts no read. Choose **Read Swift Tables
  from Binary…** on the report overview.

The application reads the ARM64 slice whose size and SHA-256 are those of the report, and
no other. For an app it reads the principal executable; if the app is refused, choose the
executable inside it. While the report is open, an export of the audit cannot replace a file that
was read.

## What is shown

- **Overview, "Swift tables":** how many eligible functions have an entry, how many
  findings are not eligible and why, and whether some tables or entries were not read.
- **Function list:** for a function without a name, its entry, or how many entries lead
  to it.
- **Function, "Swift tables":** every entry, in the order of the tables. None is preferred.
- **Search:** the one-line description and the imported name of a function's entries find it. Of
  a function with very many entries only the first ones are searched.

A finding is eligible when its boundary comes from `LC_FUNCTION_STARTS` and its section has no
embedded data and no relocations. An entry is joined to it only when the entry leads to exactly
the start of the function
([rules](swift/SWIFT_FUNCTION_MAP_CONTRACT.md#9-beside-an-audit)). A function without an
entry may still be a method or a witness. A method has a position and a kind; only an
imported symbol gives a name.

Roles are not part of exported reports, comparisons or batch results.
