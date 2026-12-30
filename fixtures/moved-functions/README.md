# moved-functions fixture

`moved.S` is owned ARM64 assembly. It is built twice into stripped dylibs that are inspected as data and never
executed:

| Image | Contents |
| --- | --- |
| `before.macho` | Twelve functions, one imported call and one data word |
| `after.macho` | The same functions, two added in front of them and one between a branch and its target; the data word is a page further along |

Every function of `before.macho` therefore sits at another address in `after.macho` without being edited. Together
their findings carry each kind of observation text that a move rewrites: call-site return addresses, branch targets
with the refused instruction word (a `B` that leaves its function and a `BL` to an import stub), a refused `ADRP`
whose page distance changes, metadata ranges in frame and DWARF mode, and DWARF encodings whose table offset moves. A frame function with one call, a frameless
function and a refused instruction without a target are included as well.

Build (macOS and Xcode; existing outputs are not replaced):

    bash fixtures/moved-functions/build.sh --output-dir build/moved-functions

The committed images were built with Apple clang 21.0.0 (clang-2100.5.3.3) using the compile and `strip -x`
commands in `build.sh`:

| Image | SHA-256 |
| --- | --- |
| `before.macho` | `df76294c8ef239c8dfcf1b798f561b6bd57434ad97d20c7e7dcc15251f7c7609` |
| `after.macho` | `9e50dc95e967cf6ef042359d959768d6e264801a0ca0ba646c1f7402f33f73d9` |

`observation-rule.json` is the table that holds the Python and native `finding-observation-v2` rules to the same
answers. Each case replaces top-level keys of `base` to form two findings; `equal_v1` is the answer of the rule of
comparisons that record none, and `equal_v2` the answer of the new rule. The answers follow from the rule's
definition in [Matched change labels](../../docs/MATCHED_CHANGE_LABELS.md).

`tests/test_moved_functions.py` checks the table and audits and compares both images.
