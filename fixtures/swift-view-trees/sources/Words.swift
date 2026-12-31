import SwiftUI

struct Words: View {
    var flag: Bool

    var body: some View {
        VStack {
            Text("")
            Text("fifteen bytes!!")
            Text("sixteen bytes!!!")
            Text("Łódź café")
            Text("naïve façade über crème brûlée")
            Label("quill and ink", systemImage: "pencil")
            Toggle("Keep the lamp lit overnight", isOn: .constant(true))
            Text(flag ? "left hand side" : "right hand side")
        }
    }
}

@main struct WordsApp: App {
    var body: some Scene {
        WindowGroup {
            Words(flag: true)
        }
    }
}
