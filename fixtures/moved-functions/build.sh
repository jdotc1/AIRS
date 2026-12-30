#!/bin/bash
# Build the owned moved-function pair. The images are never loaded or executed.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
OUTPUT_DIR="$SCRIPT_DIR/../../build/moved-functions"

usage() {
    cat <<'USAGE'
Usage: bash fixtures/moved-functions/build.sh [--output-dir DIRECTORY]

Requires macOS and Xcode. Writes before.macho and after.macho, two stripped
ARM64 dylibs built from moved.S. Existing outputs are not replaced.
USAGE
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --output-dir)
            if [ "$#" -lt 2 ]; then usage >&2; exit 2; fi
            OUTPUT_DIR="$2"; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
done
if [ "$(uname -s)" != "Darwin" ]; then
    printf '%s\n' 'Owned compiler-fixture builds require macOS and the Apple toolchain.' >&2
    exit 2
fi
mkdir -p "$OUTPUT_DIR"
OUTPUT_DIR="$(cd "$OUTPUT_DIR" && pwd)"
if [ -e "$OUTPUT_DIR/before.macho" ] || [ -e "$OUTPUT_DIR/after.macho" ]; then
    printf '%s\n' 'Owned outputs already exist. Choose a fresh --output-dir for this run.' >&2
    exit 2
fi

build() {
    local output="$1"; shift
    # An explicit install name and no -g keep build paths out of the image.
    /usr/bin/xcrun clang -arch arm64 -dynamiclib -mmacosx-version-min=27.0 "$@" \
        -install_name @rpath/libairs-moved.dylib "$SCRIPT_DIR/moved.S" -o "$OUTPUT_DIR/$output"
    /usr/bin/xcrun strip -x "$OUTPUT_DIR/$output"
}
build before.macho
build after.macho -DAIRS_GROWN

/usr/bin/xcrun clang --version | head -n 1
/usr/bin/shasum -a 256 "$OUTPUT_DIR/before.macho" "$OUTPUT_DIR/after.macho" | sed "s|$OUTPUT_DIR/||"
