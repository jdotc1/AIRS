import SwiftUI

func refillOil() {
    print("oil refilled")
}

@inline(never) func trim(to height: Int) {
    print("wick trimmed to", height)
}

struct LanternBadge: View {
    var colour: String

    var body: some View {
        Text(colour)
            .padding(3)
            .border(Color.orange)
    }
}

struct LanternList: View {
    var count: Int

    var body: some View {
        VStack {
            Text("Lantern shelf")
                .font(.headline)
                .padding(6)
                .background(Color.yellow)
                .opacity(0.8)
            Button("Trim the wick") { [height = count * 2] in
                trim(to: height)
            }
            Button("Refill the oil", action: refillOil)
            HStack {
                LanternBadge(colour: "amber")
                LanternBadge(colour: "amber")
            }
            if count > 2 {
                Text("The shelf is crowded")
            } else {
                Image(systemName: "lamp.table")
            }
            ForEach(["copper", "brass", "pewter"], id: \.self) { metal in
                Text(metal)
            }
        }
    }
}

struct LedgerView: View {
    var body: some View {
        Text("Nothing owed")
            .frame(width: 220)
            .padding()
    }
}

@main struct ShelfApp: App {
    var body: some Scene {
        WindowGroup("Lanterns", id: "lanterns") {
            LanternList(count: 3)
        }
        Window("Ledger", id: "ledger") {
            LedgerView()
        }
    }
}
