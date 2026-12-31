import SwiftUI

// Values that depend on the path taken to a call, and types whose names and arguments are easy to mistake.

@inline(never) func mark(_ number: Int) { print(number) }
@inline(never) func ring() { print("ring") }
@inline(never) func knock() { print("knock, and a longer line") }

/// The action of one button is one of two closures.
struct EitherClosure: View {
    let first: Bool

    var body: some View {
        let chosen: () -> Void
        if first {
            mark(1)
            chosen = { ring() }
        } else {
            mark(2)
            chosen = { knock() }
        }
        return Button("Either closure", action: chosen)
    }
}

/// The action of one button is one of two functions.
struct EitherFunction: View {
    let first: Bool

    var body: some View {
        let chosen: () -> Void
        if first {
            mark(3)
            chosen = ring
        } else {
            mark(4)
            chosen = knock
        }
        return Button(action: chosen) { Text("Either function") }
    }
}

/// The title of one button is one of two keys.
struct EitherTitle: View {
    let first: Bool

    var body: some View {
        let title: LocalizedStringKey
        if first {
            mark(5)
            title = "Open the gate"
        } else {
            mark(6)
            title = "Close the gate"
        }
        return Button(title) { ring() }
    }
}

struct TwoInARow: View {
    var body: some View {
        SwiftUI.VStack {
            Button("Upper") { ring() }
            Button("Lower") { knock() }
        }
    }
}

/// A key that was made before another button's key is made.
struct StoredTitle: View {
    var body: some View {
        let kept: LocalizedStringKey = "Kept for later"
        let early = Button("Made at once") { ring() }
        return SwiftUI.VStack {
            early
            Button(kept) { knock() }
        }
    }
}

/// Titles that are `String`s, not keys.
struct PlainTitles: View {
    var name: String

    var body: some View {
        SwiftUI.VStack {
            Button(name) { ring() }
            Button("Ask " + name) { knock() }
        }
    }
}

/// An own view with the name of one of SwiftUI's.
struct VStack<Content: View>: View {
    let content: Content

    var body: some View { content }
}

struct Outer<Head: View>: View {
    struct Inner<Tail: View>: View {
        let head: Head
        let tail: Tail

        var body: some View {
            SwiftUI.VStack {
                head
                tail
            }
        }
    }

    let head: Head

    var body: some View { Inner(head: head, tail: Divider()) }
}

protocol Plate: View {}

extension Plate {
    var body: some View { Text("Shared plate") }
}

struct RoundPlate: Plate {}
struct SquarePlate: Plate {}

struct PathsHome: View {
    var body: some View {
        SwiftUI.VStack {
            EitherClosure(first: true)
            EitherFunction(first: false)
            EitherTitle(first: true)
            TwoInARow()
            StoredTitle()
            PlainTitles(name: "again")
            VStack(content: Spacer())
            Outer<Text>.Inner(head: Text("Head"), tail: Image(systemName: "bell"))
            Outer(head: Text("Alone"))
            RoundPlate()
            SquarePlate()
        }
    }
}

@main struct PathsApp: App {
    var body: some Scene {
        WindowGroup { PathsHome() }
    }
}
