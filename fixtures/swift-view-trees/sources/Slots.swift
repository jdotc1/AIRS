import SwiftUI

// Where a view stands among its neighbours: one element of a tuple, or all that a block gives.

@inline(never) func act(_ number: Int) { print(number) }

/// Neighbours of one type with different actions.
struct Neighbours: View {
    var body: some View {
        VStack {
            Button("North") { act(1) }
            Button("South") { act(2) }
            Button("East") { act(3) }
        }
    }
}

/// Views of other types between two buttons.
struct Spaced: View {
    var body: some View {
        VStack {
            Button("Above") { act(4) }
            Text("Between the two")
            Spacer()
            Button("Below") { act(5) }
        }
    }
}

/// A branch is one element of its group and holds groups of its own.
struct Branched: View {
    let flag: Bool

    var body: some View {
        VStack {
            Button("Before") { act(6) }
            if flag {
                Button("Then first") { act(7) }
                Button("Then second") { act(8) }
            } else {
                Text("Otherwise")
            }
            Button("After") { act(9) }
        }
    }
}

/// Two tuples of one type, made in one function.
struct TwoTuples: View {
    var body: some View {
        let upper = TupleView((Button("Upper left") { act(10) }, Button("Upper right") { act(11) }))
        let lower = TupleView((Button("Lower left") { act(12) }, Button("Lower right") { act(13) }))
        return VStack {
            upper
            lower
        }
    }
}

/// The same two values stand in two groups.
struct UsedTwice: View {
    var body: some View {
        let one = Button("Used twice") { act(14) }
        let other = Button("Beside it") { act(15) }
        return VStack {
            HStack {
                one
                other
            }
            HStack {
                other
                one
            }
        }
    }
}

/// A button that is made and thrown away.
struct ThrownAway: View {
    var body: some View {
        _ = Button("Thrown away") { act(16) }
        return VStack {
            Button("Shown first") { act(17) }
            Button("Shown second") { act(18) }
        }
    }
}

/// Which of two buttons stands first depends on a condition.
struct Swapped: View {
    let flag: Bool

    var body: some View {
        var first = Button("Left or right") { act(19) }
        var second = Button("Right or left") { act(20) }
        if flag { swap(&first, &second) }
        return VStack {
            first
            second
        }
    }
}

/// A value is copied, and its variable is then given another one.
struct Overwritten: View {
    var body: some View {
        var kept = Button("Copied before") { act(21) }
        let copy = kept
        kept = Button("Written after") { act(22) }
        return VStack {
            copy
            kept
        }
    }
}

/// One element of a group stands for as many views as there are items.
struct Repeated: View {
    let count: Int

    var body: some View {
        VStack {
            ForEach(0..<count, id: \.self) { index in
                Button("Each item") { act(index) }
                Text("Under each item")
            }
            Button("Past the items") { act(23) }
        }
    }
}

/// A container that calls its closure twice.
struct Twice<Content: View>: View {
    let content: () -> Content

    init(@ViewBuilder content: @escaping () -> Content) { self.content = content }

    var body: some View {
        VStack {
            content()
            content()
        }
    }
}

struct Doubled: View {
    var body: some View {
        Twice {
            Button("Shown twice") { act(24) }
            Text("Twice as well")
        }
    }
}

/// One element alone: there is no tuple.
struct Alone: View {
    var body: some View {
        VStack {
            Button("On its own") { act(25) }
        }
    }
}

/// The body is the button itself.
struct Bare: View {
    var body: some View { Button("The whole body") { act(26) } }
}

/// One value in two places of one group.
struct SamePlaceTwice: View {
    var body: some View {
        let again = Button("In two places") { act(27) }
        return HStack {
            again
            again
        }
    }
}

/// Two groups whose elements have equal types.
struct TwinRows: View {
    var body: some View {
        VStack {
            HStack {
                Button("Row one, left") { act(28) }
                Button("Row one, right") { act(29) }
            }
            HStack {
                Button("Row two, left") { act(30) }
                Button("Row two, right") { act(31) }
            }
        }
    }
}

/// Modifiers around an element.
struct Shortcuts: View {
    let flag: Bool

    var body: some View {
        VStack {
            Button("With a shortcut") { act(32) }.keyboardShortcut("a")
            Button("May be disabled") { act(33) }.disabled(flag)
        }
    }
}

@inline(never) func handed<Value: View>(_ value: Value) -> Value {
    act(34)
    return value
}

/// A value that goes through a function of the program before it is used.
struct Handed: View {
    var body: some View {
        VStack {
            handed(Button("Handed on") { act(35) })
            Button("Not handed on") { act(36) }
        }
    }
}

/// Two texts, one of them with a modifier.
struct TextRow: View {
    var body: some View {
        HStack {
            Text("Plain text")
            Spacer()
            Text("Bold text").bold()
        }
    }
}

/// The literal of the one `Text` is not what the node shows.
struct DecoyLabel: View {
    let title: Text

    var body: some View { title.accessibilityLabel(Text("decoy label")) }
}

/// The branch with the node's `Text` shows a parameter; the literal goes to the other branch's label.
struct DecoyBranch: View {
    let flag: Bool
    let given: Text

    var body: some View {
        if flag {
            given
        } else {
            Divider().accessibilityLabel(Text("on the divider"))
        }
    }
}

protocol Maker { func make() -> Text }
struct RealMaker: Maker { func make() -> Text { Text(verbatim: "from the maker") } }

/// The node's value comes from a call through a protocol; the one `Text` made here is thrown away.
struct UnseenMaker: View {
    let maker: any Maker

    var body: some View {
        _ = Text("made and dropped")
        return maker.make()
    }
}

struct SlotsHome: View {
    @State private var flag = false

    var body: some View {
        VStack {
            Neighbours()
            Spaced()
            Branched(flag: flag)
            TwoTuples()
            UsedTwice()
            ThrownAway()
            Swapped(flag: flag)
            Overwritten()
            Repeated(count: 3)
            Doubled()
            Alone()
            Bare()
            SamePlaceTwice()
            TwinRows()
            Shortcuts(flag: flag)
            Handed()
            TextRow()
            DecoyLabel(title: Text(verbatim: "shown title"))
            DecoyBranch(flag: flag, given: Text(verbatim: "given text"))
            UnseenMaker(maker: RealMaker())
        }
    }
}

@main struct SlotsApp: App {
    var body: some Scene {
        WindowGroup { SlotsHome() }
    }
}
