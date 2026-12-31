import SwiftUI

struct Plain: ViewModifier {
    func body(content: Content) -> some View { content }
}

struct Swapped: ViewModifier {
    func body(content: Content) -> some View { Text("swapped out") }
}

struct Either: View {
    var first: Bool
    var second: Bool

    var body: some View {
        if first {
            Text("first way")
        } else if second {
            Image(systemName: "leaf")
        }
    }
}

struct Five: View {
    var pick: Int

    var body: some View {
        switch pick {
        case 0: Text("zero")
        case 1: Divider()
        case 2: Spacer()
        case 3: Color.red
        default: EmptyView()
        }
    }
}

struct Joined: View {
    var body: some View {
        Text("joined").modifier(Plain().concat(Swapped()))
    }
}

struct Wedge: Shape {
    func path(in rect: CGRect) -> Path { Path(rect) }
}

struct Hosted: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView { NSView() }
    func updateNSView(_ view: NSView, context: Context) {}
}

struct Presented: View {
    @State private var open = false

    var body: some View {
        Text("presenter")
            .sheet(isPresented: $open) {
                Image(systemName: "tray")
            }
            .toolbar {
                Button("Stow") {}
            }
            .navigationTitle("Cellar")
    }
}

struct Frame<Inner: View>: View {
    let inner: Inner

    var body: some View {
        VStack {
            inner
            Wedge()
        }
    }
}

struct Mixed: View {
    var body: some View {
        VStack {
            Frame(inner: Text("framed"))
            Frame(inner: Divider())
            Hosted()
        }
    }
}

struct Newer: View {
    var body: some View {
        if #available(macOS 26, *) {
            return pass(Text("newer"))
        } else {
            return pass(Divider())
        }
    }

    func pass<V: View>(_ view: V) -> V { view }
}

struct Gated: View {
    var body: some View {
        VStack {
            if #available(macOS 26, *) {
                Text("gated")
            } else {
                Divider()
            }
        }
    }
}

enum Stored {
    static let line: @Sendable @MainActor () -> Text = { Text("from a stored closure") }
    @MainActor static let scene = WindowGroup("Held", id: "held") { Text("held scene") }
}

@main struct FormsApp: App {
    var body: some Scene {
        let kept = Stored.scene
        _ = WindowGroup("Dropped", id: "dropped") { Text("dropped scene") }
        return scenes(kept)
    }

    @SceneBuilder func scenes(_ kept: some Scene) -> some Scene {
        kept
        WindowGroup("Forms", id: "forms", content: Stored.line)
        WindowGroup("Parts", id: "parts") {
            Either(first: false, second: true)
            Five(pick: 1)
            Joined()
            Presented()
            Mixed()
            Newer()
            Gated()
        }
    }
}
