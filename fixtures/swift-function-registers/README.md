# Owned examples for the function register reader

These files check the [register contract](../../docs/swift/SWIFT_FUNCTION_REGISTERS_CONTRACT.md).
The expected answers come from worked examples and the compiler. Neither register reader
participates in making them.

| Image | Origin | What to check |
| --- | --- | --- |
| `synthetic-registers` | 132 functions assembled from `cases.py` | Each instruction sequence has its expected input, preservation and refusal information beside it. |
| `compiled-registers` | Ten leaves in `RegisterSamples.swift` | Final machine IR gives the live inputs and omits unused arguments. The leaves have no callee saves. |
| `frame-registers` | Three functions in `RegisterFrames.swift` | One leaf and two callers share a text range. Each caller saves and restores six registers around one or two calls. |
| `result-registers` | 35 functions assembled from `results.py` | Two imports through the same slot, frame escapes, differing final widths, tail calls, loops and overwrites after a call. |

`compiler.py` extracts instructions and live-in registers, grouping W and X under X and scalar
floating-point registers under V. It also checks the two callers' save lists. The three linked
bodies stay in order so that all three direct calls still reach the leaf. `cases.py` writes
only the instruction words and the tables needed by the fixtures into small, separate Mach-O
images. It uses the metadata reader for image identity and the canonical JSON encoding.
The examples are inputs to readers. Never load or run them.

The original answers stay in `expected/`. Version 2 uses `expected-v2/`. The first three
images retain their original bytes. For those images `results.py` pairs the existing
preservation and input answers with the last destinations read from the assembly.
In the fourth image, a literal stub and an ADRP stub address a single synthetic
chained binding. The edits in `binding-changes.json` and `provider-changes.json`
each apply to a fresh in-memory copy. The `remaining` list gives the zero-based
indices of accepted stubs after that edit. An omitted list means neither survived.
The cases also cover an alternate load command with no flags and a segment record
whose declared length excludes one or both bytes of its page start.

## Reproducing the fixtures

From the repository root, use a shell with arrays, Xcode 27.3 and Python 3.11 or newer.
The commands write compiler intermediates under the ignored build directory. An updated
compiler may choose different instructions, saves or live-ins. Inspect those differences
before updating the recorded answers.

```sh
set -eu
out="$PWD/build/register-fixtures"
mkdir -p "$out/cache"
cd fixtures/swift-function-registers
flags=(-swift-version 6 -target arm64-apple-macos27.0 -parse-as-library -O
       -whole-module-optimization -file-prefix-map "$PWD"=. -module-cache-path "$out/cache")

python3 -I -B cases.py --assembly > "$out/hand.s"
xcrun clang -target arm64-apple-macos27.0 -c "$out/hand.s" -o "$out/hand.o"
xcrun llvm-objdump --disassemble --reloc "$out/hand.o" > "$out/hand.txt"
xcrun nm -n "$out/hand.o" > "$out/hand.nm"

samples=("${flags[@]}" -module-name RegisterSamples)
xcrun swiftc "${samples[@]}" -c RegisterSamples.swift -o "$out/samples.o"
xcrun swiftc "${samples[@]}" -c RegisterSamples.swift -Xllvm -stop-before=aarch64-asm-printer -o "$out/samples.mir"
xcrun llvm-objdump --disassemble --reloc "$out/samples.o" > "$out/samples.s"
xcrun nm -n "$out/samples.o" > "$out/samples.nm"
python3 -I -B compiler.py "$out" > compiler.json
python3 -I -B cases.py --write "$out"

frames=("${flags[@]}" -module-name RegisterFrames)
xcrun swiftc "${frames[@]}" -c RegisterFrames.swift -o "$out/frames.o"
xcrun swiftc "${frames[@]}" -c RegisterFrames.swift -Xllvm -stop-before=aarch64-asm-printer -o "$out/frames.mir"
xcrun swiftc "${frames[@]}" -emit-library "$out/frames.o" -Xlinker -reproducible \
    -Xlinker -install_name -Xlinker @rpath/frames.dylib -o "$out/frames.full"
xcrun llvm-objdump -d "$out/frames.full" > "$out/frames.s"
xcrun nm -n "$out/frames.full" > "$out/frames.nm"
python3 -I -B compiler.py "$out" --frames > frames.json
python3 -I -B cases.py --frames

python3 -I -B results.py --emit > "$out/results.s"
xcrun clang -target arm64-apple-macos27.0 -c "$out/results.s" -o "$out/results.o"
xcrun llvm-objdump --disassemble --reloc "$out/results.o" > "$out/results.txt"
xcrun nm -n "$out/results.o" > "$out/results.nm"
python3 -I -B results.py --write "$out"
```

Keep the image files, the compiler records, both expected document sets and the corresponding
entries in [the reference digest list](../swift-references/digests.json) together.
