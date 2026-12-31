import SwiftUI

final class Tally {
    var total = 0
}

struct Card: View {
    let code: Int
    let title: String
    let tally: Tally
    @Binding var on: Bool

    var body: some View {
        let limit = 42
        let flag = true
        let name = "lamp oil"
        let made = Tally()
        var count = 7
        count += code
        return VStack {
            Button("limit") { print(limit) }
            Button("flag") { print(flag) }
            Button("name") { print(name) }
            Button("made") { made.total += 1 }
            Button("tally") { [tally] in tally.total += 1 }
            Button("code") { [code] in print(code) }
            Button("on") { [$on] in $on.wrappedValue.toggle() }
            Button("pair") { [code, title] in print(code, title) }
            Button("count") { count += 1 }
            Button("both") { [limit = 42, name = "lamp oil", tally] in print(limit, name, tally.total) }
            Button("wick") { [wick = "a wick longer than fifteen bytes", flag = false] in print(wick, flag) }
        }
    }
}

@main struct KeptApp: App {
    @State private var on = false

    var body: some Scene {
        WindowGroup { Card(code: 5, title: "oil", tally: Tally(), on: $on) }
    }
}
