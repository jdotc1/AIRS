import SwiftUI
import LumenUI
import LumenTokens

/// A link in the theme's accent. The system's link style takes the system's blue, whatever the tint.
struct SwiftLinkStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        Label(configuration: configuration)
    }

    private struct Label: View {
        let configuration: Configuration
        @Environment(\.lumenPalette) private var palette
        @Environment(\.isEnabled) private var isEnabled

        var body: some View {
            configuration.label
                .foregroundStyle(palette[.accent])
                .opacity(!isEnabled ? 0.5 : configuration.isPressed ? 0.6 : 1)
                .contentShape(Rectangle())
                .pointerStyle(.link)
        }
    }
}

/// A type as the image prints it. One that is long, as an opaque result is, shows two lines until it is opened.
struct SwiftTypeText: View {
    let text: String
    /// Words before and after the type, in the secondary color.
    private let lead: String
    private let tail: String
    @State private var isOpen = false
    @State private var whole: CGFloat = 0
    @State private var shown: CGFloat = 0

    init(_ text: String, lead: String = "", tail: String = "") {
        self.text = text
        self.lead = lead
        self.tail = tail
    }

    private var line: Text {
        let before = Text(lead).foregroundStyle(.secondary)
        let after = Text(tail).foregroundStyle(.secondary)
        return Text("\(before)\(Text(text))\(after)")
    }

    var body: some View {
        // Nothing short can need a third line in any column of these pages.
        if lead.utf8.count + text.utf8.count + tail.utf8.count <= 60 {
            line.textSelection(.enabled).fixedSize(horizontal: false, vertical: true)
        } else {
            VStack(alignment: .leading, spacing: Lumen.Space.s2) {
                line.lineLimit(isOpen ? nil : 2).textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                    .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { shown = $0 }
                    .background(alignment: .top) {
                        line.fixedSize(horizontal: false, vertical: true).hidden()
                            .accessibilityHidden(true)
                            .onGeometryChange(for: CGFloat.self) { $0.size.height } action: { whole = $0 }
                    }
                if isOpen || whole > shown + 1 {
                    Button(isOpen ? "Show less" : "Show all") { isOpen.toggle() }
                        .buttonStyle(SwiftLinkStyle())
                }
            }
        }
    }
}
