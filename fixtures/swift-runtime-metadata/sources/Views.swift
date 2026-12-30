// A small SwiftUI application for view types and their generic bodies. Compiled only, never run.
import Observation
import SwiftUI

@Observable
final class Catalog {
    var items: [Item] = [Item(identifier: 1, title: "first")]
    var selection: Int?
}

struct Item: Identifiable, Hashable {
    let identifier: Int
    var title: String
    var id: Int { identifier }
}

struct WidthKey: PreferenceKey {
    static var defaultValue: CGFloat { 0 }
    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}

struct Framed: ViewModifier {
    @Environment(\.colorScheme) private var scheme
    var inset: CGFloat

    func body(content: Content) -> some View {
        content
            .padding(inset)
            .border(scheme == .dark ? Color.white : Color.black)
    }
}

struct Pressable: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.5 : 1)
    }
}

struct Panel<Content: View>: View {
    let heading: String
    @ViewBuilder var content: () -> Content

    var body: some View {
        VStack(alignment: .leading) {
            Text(heading).font(.headline)
            content()
        }
    }
}

struct Row: View {
    let item: Item

    var body: some View {
        HStack {
            Text(item.title)
            Spacer()
            Badge(count: item.identifier)
        }
    }
}

private struct Badge: View {
    let count: Int

    var body: some View {
        if count > 1 {
            Text(count, format: .number).bold()
        } else {
            Image(systemName: "circle")
        }
    }
}

struct Editor: View {
    @Binding var title: String
    @State private var draft = ""
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack {
            TextField("Title", text: $draft)
            Button("Save") {
                title = draft
                dismiss()
            }
            .buttonStyle(Pressable())
        }
        .onAppear { draft = title }
    }
}

struct Sidebar: View {
    @Environment(Catalog.self) private var library
    @State private var width: CGFloat = 0

    var body: some View {
        @Bindable var library = library
        List(selection: $library.selection) {
            ForEach(library.items) { item in
                Row(item: item).tag(item.identifier)
            }
        }
        .onPreferenceChange(WidthKey.self) { _ in }
    }
}

struct Detail: View {
    @Environment(Catalog.self) private var library
    @State private var showsEditor = false
    @State private var title = "Untitled"

    var body: some View {
        Panel(heading: title) {
            summary
            footer(count: library.items.count)
        }
        .modifier(Framed(inset: 8))
        .sheet(isPresented: $showsEditor) {
            Editor(title: $title)
        }
    }

    var summary: some View {
        Text("Selected \(library.selection ?? 0)")
    }

    func footer(count: Int) -> some View {
        HStack {
            ForEach(0..<min(count, 3), id: \.self) { index in
                Text("\(index)")
            }
            Button("Edit") { showsEditor = true }
        }
    }
}

struct Root: View {
    @State private var library = Catalog()

    var body: some View {
        NavigationSplitView {
            Sidebar()
        } detail: {
            Detail()
        }
        .environment(library)
    }
}

@main
struct Gallery: App {
    var body: some Scene {
        WindowGroup {
            Root()
        }
    }
}
