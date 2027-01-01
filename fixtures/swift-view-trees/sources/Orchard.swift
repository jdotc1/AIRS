import SwiftUI

// Large builders as an application writes them: menus, sheets, switches and buttons among modifiers. The calls go
// through slots of the stack probe and through small functions that read only some of what they are handed.

enum Phase: Int, CaseIterable, Hashable { case idle, loading, ready, failed, paused, done, stale }
struct Item: Identifiable { let id: Int; var name: String; var issue: String? }

final class Store: ObservableObject {
    @Published var busy = false
    @Published var blocked = false
    @Published var locked = false
    @Published var count = 0
    @Published var limit = 10
    @Published var query = ""
    @Published var note: String?
    @Published var warning: String?
    @Published var selected: Int?
    @Published var items: [Item] = []
    @Published var recent: [String] = []
    @Published var phase = Phase.idle
    var ready: Bool { !busy && !blocked && count > 0 }
    var canAdvance: Bool { phase == .ready || phase == .paused }
    @inline(never) func tap(_ n: Int) { count += n }
    @inline(never) func run() { count += 1 }
    @inline(never) func stop() { count -= 1 }
    @inline(never) func clear() { items = [] }
    @inline(never) func can(_ n: Int) -> Bool { count > n }
    @inline(never) func open(_ s: String) { query = s }
}

struct Banner<Content: View>: View {
    let title: String
    let content: Content
    init(_ title: String, @ViewBuilder content: () -> Content) { self.title = title; self.content = content() }
    var body: some View { VStack { Text(title).font(.headline); content } }
}

struct PairPanel: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Pairs")
                Spacer()
                Button("Return Result") { store.tap(49) }
                    .disabled(store.busy)
                Button("Close Comparison") { store.tap(80) }
                    .disabled(!store.ready || store.locked)
            }
            Text("Choose one finding from each report.").font(.callout)
            HStack(alignment: .top, spacing: 16) {
                Text("baseline \(store.count)")
                Text("current \(store.limit)")
            }
            HStack {
                Button("Add Pair") {
                    if let one = store.selected { store.tap(one) }
                }
                    .disabled(store.selected == nil || store.query.isEmpty)
                Text("\(store.items.count) selected pairs")
                Spacer()
                if store.busy {
                    ProgressView().controlSize(.small)
                    Button("Cancel Pairing") { store.tap(36) }
                        .disabled(!store.ready || store.locked)
                }
                Button("Compare Pairs") { store.tap(52) }
                    .disabled(store.busy)
            }
            if let message = store.note {
                Text(message).textSelection(.enabled)
            }
        }
    }
}

struct ListShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        List {
            Button("Pick Apple") { store.tap(73) }
            Button("Pick Pear") { store.tap(65) }
            Text("note")
            Button("Pick Plum") { store.tap(5) }
        }
    }
}

struct FormShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        Form {
            Section("First") {
                Button("Prune East") { store.tap(9) }
                Button("Prune West") { store.tap(32) }
            }
            Section {
                Button("Prune Alone") { store.tap(70) }
            }
            Button("Water Trees") { store.tap(35) }
                .disabled(store.busy)
        }
    }
}

struct GridShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        Grid {
            GridRow {
                Button("Cell North") { store.tap(24) }
                Button("Cell South") { store.tap(37) }
            }
            GridRow {
                Text("x")
                Button("Cell East") { store.tap(42) }
            }
            Button("Grid Footer") { store.tap(21) }
        }
    }
}

struct ScrollShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        ScrollView {
            Button("Scroll Up Row") { store.tap(47) }
            Button("Scroll Down Row") { store.tap(73) }
        }
    }
}

struct GroupShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        VStack {
            Group {
                Button("Graft Left") { store.tap(70) }
                Button("Graft Right") { store.tap(41) }
            }
                .disabled(store.busy)
            Group {
                Button("Graft Single") { store.tap(45) }
            }
            Divider()
            Button("Graft After") { store.tap(69) }
        }
    }
}

struct ToolShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        VStack {
            Text("body")
        }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Button("Tool Primary") { store.tap(81) }
                        .disabled(store.busy)
                }
                ToolbarItemGroup {
                    Button("Tool Zoom In") { store.tap(2) }
                    Button("Tool Zoom Out") { store.tap(31) }
                    Button("Tool Zoom Reset") { store.tap(48) }
                        .help("Explains the control")
                }
            }
    }
}

struct NestShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        HStack {
            HStack {
                Button("Inner One") { store.tap(33) }
                Button("Inner Two") { store.tap(18) }
            }
            Button("Outer Middle") { store.tap(77) }
            HStack {
                Text("t")
                HStack {
                    Button("Deep One") { store.tap(70) }
                    Button("Deep Two") { store.tap(31) }
                }
                Button("Deep After") { store.tap(54) }
            }
        }
    }
}

struct SiblingShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        VStack {
            HStack {
                Button("Twin A1") { store.tap(14) }
                Button("Twin A2") { store.tap(27) }
            }
            HStack {
                Button("Twin B1") { store.tap(26) }
                Button("Twin B2") { store.tap(39) }
            }
        }
    }
}

struct SameShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        HStack {
            Button("Kind One") { store.tap(23) }
                .disabled(store.busy)
            Button("Kind Two") { store.tap(73) }
                .disabled(!store.ready || store.locked)
            Button("Kind Three") { store.tap(25) }
                .help("Explains the control")
            Button("Kind Four") { store.tap(82) }
                .buttonStyle(.bordered)
            Button("Kind Five") { store.tap(1) }
                .keyboardShortcut("j")
            Button("Kind Six") { store.tap(5) }
            Button("Kind Seven") { store.tap(85) }
                .disabled(store.busy)
            Button("Kind Eight") { store.tap(78) }
                .disabled(store.busy)
                .help("Explains the control")
                .font(.caption)
        }
    }
}

struct AloneShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        VStack {
            HStack {
                Button("Solo Row") { store.tap(75) }
                    .disabled(store.busy)
            }
            if flag {
                Button("Solo Branch") { store.tap(77) }
            } else {
                Button("Solo Other") { store.tap(29) }
                    .disabled(!store.ready || store.locked)
            }
            GroupBox {
                Button("Solo Box") { store.tap(75) }
            }
        }
    }
}

struct OddShelf: View {
    @ObservedObject var store: Store
    @State private var text = ""
    @State private var flag = false
    @State private var page = 0
    var body: some View {
        _ = Button("Spare Seed") { store.tap(3) }
        let twice = Button("Twice Seed") { store.tap(4) }
        let beside = Button("Beside Seed") { store.tap(5) }
        return VStack {
            HStack {
                twice
                beside
            }
            HStack {
                Text("m")
                beside
                twice
            }
            helper("x")
            helper("y")
            Button("Odd Last") { store.tap(38) }
        }
    }
    private func helper(_ name: String) -> some View {
        Button("Helper Seed") { store.open(name) }.disabled(store.busy)
    }
}

@main
struct OrchardApp: App {
    @StateObject private var store = Store()
    var body: some Scene {
        WindowGroup {
            ScrollView {
                ListShelf(store: store)
                FormShelf(store: store)
                GridShelf(store: store)
                ScrollShelf(store: store)
                GroupShelf(store: store)
                ToolShelf(store: store)
                NestShelf(store: store)
                SiblingShelf(store: store)
                SameShelf(store: store)
                AloneShelf(store: store)
                OddShelf(store: store)
                PairPanel(store: store)
            }
        }
    }
    }
