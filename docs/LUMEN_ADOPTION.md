# Lumen adoption and remaining UI gaps

AIRS uses the public `LumenUI` and `LumenTokens` SwiftPM products at tag `v2.1.1`, resolved to `238d146fdd987ace1d4cc1bf7a6e974657299c52` in `native/Package.resolved`. The app uses Lumen's standard metrics and installs a theme store with Lumen's core and code packs and its built-in themes only; the store reads no theme folder and saves no choice. The existing status-bar content slot owns the busy indicator and Cancel action, and the workspace switcher routes through AIRS's existing task and navigation guards. The older `native/Vendor/Lumen` snapshot remains in the repository for historical provenance and is not linked.

Since 1.5.0 a window with a sidebar comes to rest: the view that measures the system's selection inset measures once for a window and a width. Earlier releases measured at every layout, which kept a processor core partly busy for as long as an AIRS window was open.

## Remaining local UI workarounds and boundaries

- **Literal metadata previews:** `LiteralMetadataText` and `BoundedMetadataLayout` provide fully selectable, character-wrapped metadata without inserted hyphens and size the popover to its content. `LumenMetadataRow` (1.4.0) wraps at any character and stays selectable; whether it can replace them in the popover is open.
- **Highlighted paged text:** `HighlightedStringPageView` uses a bounded selectable text view with exact range highlighting and reveal. `LumenSelectableText` (1.4.0) has highlights, reveal and pages; replacing the local view is open.
- **Exact entitlement keys:** `ExactKeyField` preserves raw edit distinctions that can be lost when SwiftUI string bindings coalesce canonically equivalent Unicode. `lumenExactText` (1.4.0) turns off substitutions in a text field, but its text still goes through a string binding, so the local field stays.
- **Dialog surface:** `appDialogSurface()` applies the core palette's canvas and accent to dialogs. The app does not apply Lumen's palette root, which otherwise supplies root-level appearance and tint behavior.
- **Native toolbar grouping:** `AIRSWindowToolbar` retains a single native toolbar item around related actions to prevent AppKit relocating them independently. This host-specific arrangement has not been demonstrated to be a missing Lumen primitive; it remains a candidate for a future targeted replacement after equivalent native behavior is verified.
- **Comparison split sizing:** the entitlement comparison and standalone inspection views retain app-owned `GeometryReader`/`VSplitView` sizing for their table and detail panes. `LumenProportionalSplit` (1.4.0) keeps the ratio of two panes; replacing the local sizing is open.

AIRS-owned destination identifiers, icons, evidence formatting, file panels, operation state and cancellation guards are domain and host responsibilities rather than Lumen gaps. The list above describes specific retained adapters; it does not assert that every app-specific view should be a framework component.
