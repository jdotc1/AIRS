# Lumen 1.3.0

`Sources/LumenTokens`, `Sources/LumenUI` and `LICENSE` are those of the Lumen 1.3.0 release,
commit `3ffac7a51e8cf7a0d61a3cfc6289c927a535ce61`. That version is no longer published in the
Lumen repository, so AIRS builds it from this copy.

Reworded are a comment each in `LumenChromeStyle.swift`, `LumenRows.swift`, `LumenThemeStore.swift`
and `LumenWelcome.swift` and a sample value in a preview in `LumenComponents.swift`; no other line
differs.
`Package.swift` is reduced to the two products that AIRS links. The catalog, the command-line
tool, the test support, tests, documents and design files of the release are not included.

`scripts/lumen_source_admission.py` holds the SHA-256 of this directory and is run before an
app is packaged. A change here needs a new value there.
