# Registers at a function boundary

[Contract](../SWIFT_FUNCTION_REGISTERS_CONTRACT.md) · document `airs.swift-function-registers` ·
model `swift-function-registers-v2` · app page none

## What it answers

For every listed arm64 function, which registers still hold their entry values at every normal
return? Which entry values does the code read? Does every returning path write `x0`, `x1`
or `d0`? Each question has its own answer and, when incomplete, a reason.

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
  "inputs": {"registers": ["x0","x1","v0","v1"], "state": "complete"},
  "results": {
    "x0": {"state": "complete", "written": false},
    "x1": {"state": "complete", "written": false},
    "d0": {"state": "complete", "written": true, "width": "full"}
  }
}
```

## How far to trust it

- Preservation covers `x19` through `x29` and the low 64 bits of `v8` through `v15`. Each listed
  register must survive every normal return. An omitted register has no such proof.
- The input list includes reads on either side of a branch. A saved register becomes an input
  when code consumes the saved value, including through a supported load in another function.
- The first caller writes `d0` on every return. The second writes `x0` too, when moving an
  argument into place before its second call. A temporary can count. The model assigns no
  source-level type or meaning to these writes.
- `width` describes the final destination. A write to `w0` counts as narrow even though
  it clears the high half. If some paths end with `w0` and others with `x0`, the width is
  `mixed`. A path leaving the register untouched prevents a positive answer.
- `byConvention` means the answer assumes an ordinary imported call obeys the platform
  convention. A caller can establish a new write after such a call. The imported body's
  own inputs and result writes stay unknown.
- On an `unknown` input answer, the registers already found are a lower bound. Only a
  `complete` empty list says that the function reads no tracked entry values.

## Coverage on AIRS

On the packaged arm64 executable of AIRS 0.5.0 build 36 (`f433c67a`), the Swift and Python
version 2 readers produced identical documents for 85,264 listed functions. They retained
every complete version 1 answer. Preservation was complete for 15,953 functions, inputs for
15,283 and both for 15,279. Another 14,838 had preservation by convention.

The counts below distinguish an answer about every path from a positive answer. For example,
the reader settled the `x0` question for 15,954 functions independently. In 8,615 of them every
returning path wrote the register. The remaining 7,339 had a path leaving it untouched.

| Register | Complete | Written on all paths among complete | By convention | Written on all paths among conditional |
| --- | ---: | ---: | ---: | ---: |
| `x0` | 15,954 | 8,615 | 6,852 | 6,803 |
| `x1` | 15,954 | 4,428 | 1,545 | 1,538 |
| `d0` | 15,284 | 526 | 324 | 318 |

All three result questions were settled independently for 15,284 functions and by convention
for three more. An imported call often leaves one or two registers without a known last write.
These counts measure coverage. The [compiler examples](../../../fixtures/swift-function-registers/README.md)
provide a separate check on the answers.

For example, one function in that build copies `x21` to `x19` across a call and then copies
it back. This version follows a restore from a private save, but cannot prove a restore
through another register. Its `notRestored` reason for that function leaves `x21` unproven.

## What it declines, and how it says so

An unresolved call, a dependency cycle, an unsupported use of a frame address or a limit
can leave answers `unknown`. An unrecognized vector read can leave the inputs unknown and
a write of uncertain width can leave just one result unknown. On arm64e all answers
are `unknown` with reason `arm64e`.

A missing code range or function list gives a document with `declined` and no function rows.
The command exits with status 0 when it writes a document, including incomplete answers.
Invalid arguments, an I/O failure or a refused image give status 2.
