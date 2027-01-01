# Swift declaration syntax

[Contract](../DECLARATION_GRAMMAR_CONTRACT.md) and [version 2](../DECLARATION_GRAMMAR_V2.md) · model
`swift-declaration-syntax-v2`, pinned to `swift-6.4.2-RELEASE` · no command and no app page: a Python
library

## What it answers

What declaration a mangled `$s` symbol spells (context, name, labels, types, effects), and whether
the function itself is non-throwing, throwing or async. It reads text only.

## Example

```sh
python3 -B -c 'import sys; sys.path.insert(0, "src")
from airs.swift_declaration_grammar import parse_declaration
for s in ("$s1M1fyyKF", "$s5Views5StackV4bodyQrvg"):
    r = parse_declaration(s); print(s, r.throw_decision, r.reason)'
```

```text
$s1M1fyyKF throwing
$s5Views5StackV4bodyQrvg undecided accessor
```

The result also has `identity`, the decoded declaration: for the first symbol the function `f` of
module `M`, without parameters, with `throws`.

## How far to trust it

- A decision needs a complete function, initializer, deinitializer or metadata accessor. Only the
  outer effects count: a closure parameter that throws does not make the function throwing.
- It is a statement about the spelling of a symbol. It says nothing about how the function behaves at
  run time, and it does not admit a calling convention.
- Typed `throws(Never)` and accessors stay `undecided`.
- The check compares it with `swift-demangle` on owned symbols and on the SDK's symbol lists.

## What it declines, and how it says so

`throw_decision` is `undecided`, with a `reason` and an `offset` into the symbol: `invalid_input`,
`limit_exceeded`, `unknown_substitution`, `truncated`, `malformed_symbol`, `trailing_input`,
`thunk_or_specialization`, `unsupported_production`, `not_function_entity`, `typed_throws` or
`accessor`. It declines forms that it cannot represent fully rather than drop part of a name; the
version 2 file lists them. Lengths, depth and counts are bounded.
