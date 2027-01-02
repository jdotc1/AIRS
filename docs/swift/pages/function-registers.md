# Registers at a function boundary

[Contract](../SWIFT_FUNCTION_REGISTERS_CONTRACT.md) · document `airs.swift-function-registers` ·
model `swift-function-registers-v1` · app page none

## What it answers

For every listed arm64 function, which registers still hold their entry values at every normal
return? Which entry values does the code read? Each question has its own answer and, when the
answer is incomplete, its own reason.

## Example

```sh
airs-entitlements swift-function-registers --input fixtures/swift-function-registers/images/frame-registers.macho --lines
```

The first line describes the image and counts three functions. The first function reads `x0` and
`v0`. Each of the two callers saves and restores `d8`, `d9`, `x19`, `x20`, the frame pointer and the
link register. Those saves alone do not count as inputs. Here is the first caller, with the
line's image identifier and row tag omitted.

```json
{
  "address": "0x1000001cc",
  "preservation": {
    "registers": ["x19","x20","x21","x22","x23","x24","x25","x26","x27","x28","x29","d8","d9","d10","d11","d12","d13","d14","d15"],
    "state": "complete"
  },
  "inputs": {"registers": ["x0","x1","v0","v1"], "state": "complete"}
}
```

## How far to trust it

- Preservation covers `x19` through `x29` and the low 64 bits of `v8` through `v15`. Each listed
  register must survive every normal return. An omitted register has no such proof.
- The input list includes reads on either side of a branch. A saved register becomes an input
  when code consumes the saved value, including through a supported load in another function.
- An unused parameter can be absent. A frame pointer used in an instruction can be present.
  Neither list gives a signature, types or results.
- On an `unknown` input answer, the registers already found are a lower bound. Only a
  `complete` empty list says that the function reads no tracked entry values.

On the packaged arm64 executable of AIRS 0.5.0 build 36 (`f433c67a`), the Swift and Python
readers produced identical documents for 85,264 listed functions. Preservation was complete
for 15,953, inputs for 15,283 and both for 15,279. Those counts measure coverage. The
[compiler examples](../../../fixtures/swift-function-registers/README.md) provide a separate
check on the answers.

For example, one function in that build copies `x21` to `x19` across a call and then copies
it back. This version follows a restore from a private save, but cannot prove a restore
through another register. Its `notRestored` reason for that function leaves `x21` unproven.

## What it declines, and how it says so

An unresolved call, a dependency cycle, an unsupported use of a frame address or a limit
can leave answers `unknown`. An unrecognized vector read can leave only the inputs
unknown. On arm64e both answers are `unknown` with reason `arm64e`.

A missing code range or function list gives a document with `declined` and no function rows.
The command exits with status 0 when it writes a document, including incomplete answers.
Invalid arguments, an I/O failure or a refused image give status 2.
