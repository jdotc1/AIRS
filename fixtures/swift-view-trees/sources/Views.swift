import SwiftUI

struct Stack: View {
    var body: some View {
        VStack(spacing: 7) {
            Text("Title here")
            HStack {
                Image(systemName: "star")
                Spacer()
            }
        }
    }
}

struct Cond: View {
    var flag: Bool

    var body: some View {
        if flag {
            Text("yes")
        } else {
            Image(systemName: "no")
        }
        if flag {
            Divider()
        }
    }
}

struct Listing: View {
    var names: [String]

    var body: some View {
        List {
            ForEach(names, id: \.self) { name in
                Text(name)
            }
        }
    }
}

struct Chain: View {
    var body: some View {
        Text("chain")
            .font(.title)
            .padding(12)
            .background(Color.red)
            .frame(width: 40)
            .onAppear { print("appear") }
    }
}

struct Child: View {
    var label: String

    var body: some View {
        Text(label)
    }
}

struct Parent: View {
    var body: some View {
        VStack {
            Child(label: "a")
            Child(label: "b")
        }
    }
}

struct Action: View {
    @State private var count = 0

    var body: some View {
        Button("Add one") { count += 1 }
        Button(action: { count -= 1 }) {
            Label("Less", systemImage: "minus")
        }
    }
}

struct Erased: View {
    var flag: Bool

    func pick() -> AnyView {
        flag ? AnyView(Text("t")) : AnyView(Circle())
    }

    var body: some View {
        VStack {
            pick()
            AnyView(Child(label: "c"))
        }
    }
}

struct Wrapper<Content: View>: View {
    let content: () -> Content

    init(@ViewBuilder content: @escaping () -> Content) {
        self.content = content
    }

    var body: some View {
        VStack {
            content()
        }
        .padding()
    }
}

struct Uses: View {
    var body: some View {
        Wrapper {
            Text("inside")
            Toggle("t", isOn: .constant(true))
        }
    }
}

@main struct Demo: App {
    var body: some Scene {
        WindowGroup {
            Stack()
            Cond(flag: true)
            Listing(names: ["x"])
            Chain()
            Parent()
            Action()
            Erased(flag: false)
            Uses()
        }
    }
}
