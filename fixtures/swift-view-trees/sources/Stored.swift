import SwiftUI
import Foundation

// Actions that a stored property holds, and calls that the optimizer may give one shared tail. A URL
// field makes the offsets of the fields behind it known only at run time.

@inline(never) func ping(_ number: Int) { print(number) }

struct Command {
    let at: URL
    let perform: () -> Void
}

struct Row: View {
    let file: URL
    let first: () -> Void
    let second: () -> Void
    let maybe: (() -> Void)?
    let command: Command

    var body: some View {
        VStack {
            Button("Uses second", action: second)
            Button("Uses first", action: first)
            Button("Uses command", action: command.perform)
            if let maybe { Button("Uses maybe", action: maybe) }
            Button("Wraps first") {
                first()
                print(file)
            }
        }
    }
}

/// A generic view: its field offsets are those of one instance of the type.
struct Panel<Head: View>: View {
    let file: URL
    let head: Head
    let confirm: () -> Void
    let cancel: () -> Void

    var body: some View {
        VStack {
            head
            Button("Cancel panel", action: cancel)
            Button("Confirm panel", action: confirm)
        }
    }
}

/// Two types of one layout and one body.
struct LeftTwin: View {
    let file: URL
    let go: () -> Void
    let halt: () -> Void

    var body: some View {
        VStack {
            Button("Twin halt", action: halt)
            Button("Twin go", action: go)
        }
    }
}

struct RightTwin: View {
    let file: URL
    let run: () -> Void
    let rest: () -> Void

    var body: some View {
        VStack {
            Button("Twin halt", action: rest)
            Button("Twin go", action: run)
        }
    }
}

/// Every offset is a constant.
struct Fixed: View {
    let count: Int
    let tap: () -> Void
    let hold: () -> Void

    var body: some View {
        VStack {
            Button("Holds", action: hold)
            Button("Taps \(count)", action: tap)
        }
    }
}

/// Several calls that end alike.
struct Alike: View {
    var body: some View {
        VStack {
            Button("Alike one") { ping(1) }
            Button("Alike two") { ping(2) }
            Button("Alike three") { ping(3) }
            Button("Same code") { ping(4) }
            Button("Same code again") { ping(4) }
        }
    }
}

/// A second root with calls that end as those of the first.
struct AlsoAlike: View {
    var body: some View {
        VStack {
            Button("Also one") { ping(5) }
            Button("Also two") { ping(6) }
        }
    }
}

/// A call inside a loop.
struct Looped: View {
    let count: Int

    var body: some View {
        var made: [Button<Text>] = []
        for index in 0..<count {
            made.append(Button("In a loop") { ping(index) })
        }
        return VStack { ForEach(made.indices, id: \.self) { made[$0] } }
    }
}

/// Two actions arrive at one call by two paths.
struct TwoPaths: View {
    let flag: Bool

    var body: some View {
        let chosen: () -> Void
        if flag {
            ping(7)
            chosen = { ping(8) }
        } else {
            ping(9)
            chosen = { ping(10) }
        }
        return VStack {
            Button("Either of two", action: chosen)
            Button("Only one") { ping(11) }
        }
    }
}

struct StoredHome: View {
    @State private var flag = false
    let file = URL(fileURLWithPath: CommandLine.arguments[0])

    var body: some View {
        VStack {
            Row(file: file, first: { ping(12) }, second: { ping(13) }, maybe: { ping(14) },
                command: Command(at: file, perform: { ping(15) }))
            Panel(file: file, head: Text("Panel head"), confirm: { ping(16) }, cancel: { ping(17) })
            Panel(file: file, head: Image(systemName: "bell"), confirm: { ping(18) }, cancel: { ping(19) })
            LeftTwin(file: file, go: { ping(20) }, halt: { ping(21) })
            RightTwin(file: file, run: { ping(22) }, rest: { ping(23) })
            Fixed(count: 2, tap: { ping(24) }, hold: { ping(25) })
            Alike()
            AlsoAlike()
            Looped(count: 2)
            TwoPaths(flag: flag)
        }
    }
}

@main struct StoredApp: App {
    var body: some Scene {
        WindowGroup { StoredHome() }
    }
}
