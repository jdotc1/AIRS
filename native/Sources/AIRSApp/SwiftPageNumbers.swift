import SwiftUI
import LumenUI
import LumenTokens

/// The block at the top of a page of the open file: title and file, then what the page adds, and one line.
struct SwiftPageTop<More: View>: View {
    let title: String
    let session: SwiftSession
    /// Another part of the app has a job, so this page starts none.
    var blocked = false
    @ViewBuilder let more: More

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            VStack(alignment: .leading, spacing: Lumen.Space.s5) {
                SwiftPageHeader(title: title, session: session, blocked: blocked)
                more
            }
            .padding(.horizontal, Lumen.Space.s6)
            .padding(.vertical, Lumen.Space.s5)
            Divider()
        }
    }
}

/// One number of a document: its label in grey and its value.
struct SwiftNumber: View {
    struct Value: Identifiable, Equatable {
        let title: String
        let value: Int
        /// What follows the value, such as a size.
        var note: String?
        /// The document's own name of the number.
        var help: String?
        var id: String { title }
    }

    let number: Value

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s3) {
            Text(number.title).foregroundStyle(.secondary)
            Text(number.value.formatted()).font(.headline).monospacedDigit()
            if let note = number.note { Text(note).foregroundStyle(.secondary) }
        }
        .fixedSize()
        .help(number.help ?? "")
        .accessibilityElement(children: .combine)
    }
}

/// Numbers in one line, or in as many lines as the width needs, with the name of the group in front.
struct SwiftNumberRow: View {
    var label: String?
    let numbers: [SwiftNumber.Value]

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s6) {
            if let label { Text(label).foregroundStyle(.secondary).fixedSize() }
            ViewThatFits(in: .horizontal) {
                lines(1)
                lines(2)
                lines(3)
                lines(numbers.count)
            }
        }
    }

    private func lines(_ count: Int) -> some View {
        let size = max(1, (numbers.count + count - 1) / max(1, count))
        return VStack(alignment: .leading, spacing: Lumen.Space.s3) {
            ForEach(Array(stride(from: 0, to: numbers.count, by: size)), id: \.self) { start in
                HStack(alignment: .firstTextBaseline, spacing: Lumen.Space.s7) {
                    ForEach(numbers[start..<min(start + size, numbers.count)]) { SwiftNumber(number: $0) }
                }
            }
        }
    }
}
