import AppKit
import SwiftUI
import LumenUI
import LumenTokens

/// A list of one column as an AppKit table. A new set of rows is loaded at once, without comparing it with the
/// old one, and only the rows on screen are made and measured. The table looks as `Table` draws it: inset
/// rows, a line between them, no header.
struct SwiftRowTable<ID: Hashable, Cell: View>: NSViewRepresentable {
    /// Goes up when the set of rows, or what a row shows, changes.
    var version: Int
    var count: Int
    var id: (Int) -> ID
    /// The row that stands for an identity, or nil when the list does not show it.
    var index: (ID) -> Int?
    /// A header takes no selection.
    var isSelectable: (Int) -> Bool
    var selection: ID?
    /// Goes up when the selected row has to be scrolled into view.
    var reveals: Int
    /// A row was selected, a header was clicked, or (nil) the selection was taken away.
    var choose: (ID?) -> Void
    @ViewBuilder var cell: (Int) -> Cell

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeNSView(context: Context) -> NSScrollView {
        context.coordinator.accent = NSColor(context.environment.lumenPalette[.accentFilled])
        return context.coordinator.make()
    }

    func updateNSView(_ view: NSScrollView, context: Context) {
        context.coordinator.accent = NSColor(context.environment.lumenPalette[.accentFilled])
        context.coordinator.apply(self)
    }

    /// The page gives the list its size; the rows do not.
    func sizeThatFits(_ proposal: ProposedViewSize, nsView: NSScrollView, context: Context) -> CGSize? {
        proposal.replacingUnspecifiedDimensions()
    }

    @MainActor
    final class Coordinator: NSObject, NSTableViewDataSource, NSTableViewDelegate {
        private var parent: SwiftRowTable
        /// The theme's color of a selected row.
        var accent: NSColor?
        private var shownVersion: Int?
        private var shownReveals = 0
        /// Set while the table is changed from here, so that the change is not taken for the person's.
        private var isApplying = false
        private(set) weak var table: NSTableView?

        init(_ parent: SwiftRowTable) { self.parent = parent }

        func make() -> NSScrollView {
            let table = NSTableView()
            let column = NSTableColumn(identifier: NSUserInterfaceItemIdentifier("row"))
            column.resizingMask = .autoresizingMask
            table.addTableColumn(column)
            table.headerView = nil
            table.style = .inset
            table.gridStyleMask = .solidHorizontalGridLineMask
            table.intercellSpacing = NSSize(width: 17, height: 0)
            table.rowHeight = 24
            table.usesAutomaticRowHeights = true
            table.floatsGroupRows = false
            table.backgroundColor = .clear
            table.columnAutoresizingStyle = .lastColumnOnlyAutoresizingStyle
            table.allowsMultipleSelection = false
            table.allowsEmptySelection = true
            table.allowsTypeSelect = false
            table.dataSource = self
            table.delegate = self
            table.target = self
            table.action = #selector(clicked)
            self.table = table
            let scroll = NSScrollView()
            scroll.documentView = table
            scroll.hasVerticalScroller = true
            scroll.autohidesScrollers = true
            scroll.drawsBackground = false
            apply(parent)
            return scroll
        }

        func apply(_ next: SwiftRowTable) {
            parent = next
            guard let table else { return }
            isApplying = true
            defer { isApplying = false }
            if shownVersion != parent.version {
                shownVersion = parent.version
                table.reloadData()
                table.sizeLastColumnToFit()
            }
            select()
            if shownReveals != parent.reveals {
                shownReveals = parent.reveals
                // After this update: a table that was just made has no size yet.
                Task { @MainActor [weak self] in self?.reveal() }
            }
        }

        func tableView(_ tableView: NSTableView, rowViewForRow row: Int) -> NSTableRowView? {
            let view = SwiftAccentRowView()
            view.accent = accent
            return view
        }

        /// The highlight follows the identity, wherever its row now stands.
        private func select() {
            guard let table else { return }
            let row = parent.selection.flatMap(parent.index)
            if let row {
                if table.selectedRow != row {
                    table.selectRowIndexes(IndexSet(integer: row), byExtendingSelection: false)
                }
            } else if table.selectedRow >= 0 {
                table.deselectAll(nil)
            }
        }

        /// A row that is wholly in sight stays where it is; another one is brought to the middle.
        private func reveal(_ tries: Int = 0) {
            guard let table, let row = parent.selection.flatMap(parent.index), row < table.numberOfRows else { return }
            table.enclosingScrollView?.layoutSubtreeIfNeeded()
            // A table that was just made has no height yet.
            if table.visibleRect.height <= 0 {
                if tries < 10 {
                    Task { @MainActor [weak self] in
                        try? await Task.sleep(for: .milliseconds(20))
                        self?.reveal(tries + 1)
                    }
                }
                return
            }
            if table.visibleRect.contains(table.rect(ofRow: row)) { return }
            // Heights above the row are estimates until its neighbours have been made, so the place is taken again.
            for _ in 0..<3 {
                let rect = table.rect(ofRow: row), height = table.visibleRect.height
                let top = max(0, min(rect.midY - height / 2, table.bounds.height - height))
                table.scroll(NSPoint(x: 0, y: top))
                table.layoutSubtreeIfNeeded()
            }
        }

        func numberOfRows(in tableView: NSTableView) -> Int { parent.count }

        func tableView(_ tableView: NSTableView, viewFor tableColumn: NSTableColumn?, row: Int) -> NSView? {
            let identifier = NSUserInterfaceItemIdentifier("cell")
            let view = tableView.makeView(withIdentifier: identifier, owner: nil) as? SwiftRowCell<Cell>
                ?? SwiftRowCell<Cell>(identifier: identifier)
            view.show(parent.cell(row), width: tableColumn?.width ?? tableView.bounds.width)
            return view
        }

        func tableView(_ tableView: NSTableView, shouldSelectRow row: Int) -> Bool { parent.isSelectable(row) }

        /// The model is told after the table has finished, so that nothing changes the table from inside one
        /// of its own calls.
        func tableViewSelectionDidChange(_ notification: Notification) {
            guard !isApplying, let table else { return }
            let row = table.selectedRow
            let chosen = row >= 0 && row < parent.count ? parent.id(row) : nil
            Task { @MainActor [weak self] in
                guard let self else { return }
                parent.choose(chosen)
                // A model that keeps its selection changes nothing, so the highlight is put back here.
                await Task.yield()
                apply(parent)
            }
        }

        @objc private func clicked() {
            guard let table else { return }
            let row = table.clickedRow
            guard row >= 0, row < parent.count, !parent.isSelectable(row) else { return }
            let header = parent.id(row)
            Task { @MainActor [weak self] in self?.parent.choose(header) }
        }
    }
}

/// Titled groups of rows as one numbered list: each group's title, then its rows.
struct SwiftSectionLines<Row: Identifiable & Sendable>: Sendable where Row.ID: Sendable {
    enum ID: Hashable, Sendable {
        case section(String)
        case row(Row.ID)
    }

    /// A group without a title has no line of its own.
    let sections: [(title: String?, rows: [Row])]
    let version: Int
    let count: Int
    /// The number of each group's title.
    private let starts: [Int]

    init(_ sections: [(title: String?, rows: [Row])], _ version: Int) {
        self.sections = sections
        self.version = version
        var starts: [Int] = []
        var count = 0
        for section in sections {
            starts.append(count)
            count = count.advanced(by: section.rows.count.advanced(by: section.title == nil ? 0 : 1))
        }
        self.starts = starts
        self.count = count
    }

    /// The row on a line, or no row where a group's title stands.
    func line(_ number: Int) -> (title: String?, row: Row?) {
        var low = 0, high = starts.count
        while high - low > 1 {
            let middle = (low + high) / 2
            if starts[middle] <= number { low = middle } else { high = middle }
        }
        let inside = number - starts[low] - (sections[low].title == nil ? 0 : 1)
        return (sections[low].title, inside < 0 ? nil : sections[low].rows[inside])
    }

    func id(_ number: Int) -> ID {
        let found = line(number)
        return found.row.map { .row($0.id) } ?? .section(found.title ?? "")
    }

    func number(of id: ID) -> Int? {
        guard case .row(let sought) = id else { return nil }
        for (section, start) in zip(sections, starts) {
            if let place = section.rows.firstIndex(where: { $0.id == sought }) { return start + (section.title == nil ? 0 : 1) + place }
        }
        return nil
    }
}

/// The title of a group, as `Table` shows a section's.
struct SwiftSectionTitle: View {
    let title: String
    let isFirst: Bool

    var body: some View {
        Text(title).font(.subheadline.bold()).foregroundStyle(.secondary)
            .lineLimit(1).truncationMode(.tail)
            .frame(height: 20)
            // A group stands apart from the one above it.
            .padding(.top, isFirst ? 0 : 20)
    }
}

/// A selected row of the focused list in the theme's color rather than the system's. Without focus it keeps
/// the system's gray.
final class SwiftAccentRowView: NSTableRowView {
    var accent: NSColor?

    override func drawSelection(in dirtyRect: NSRect) {
        guard isEmphasized, let accent else { return super.drawSelection(in: dirtyRect) }
        accent.setFill()
        NSBezierPath(roundedRect: bounds.insetBy(dx: 10, dy: 0), xRadius: 8, yRadius: 8).fill()
    }
}

/// A reused cell. Its height is that of its content at the present width.
final class SwiftRowCell<Content: View>: NSTableCellView {
    private var host: NSHostingController<SwiftRowContent<Content>>?
    private var content: Content?
    private var measured: CGFloat = 0
    private lazy var height = heightAnchor.constraint(equalToConstant: 24)

    init(identifier: NSUserInterfaceItemIdentifier) {
        super.init(frame: .zero)
        self.identifier = identifier
    }

    required init?(coder: NSCoder) { nil }

    func show(_ next: Content, width: CGFloat) {
        content = next
        update()
        measure(width)
    }

    /// On a selected row of a focused table the text has to be drawn for the accent color behind it.
    override var backgroundStyle: NSView.BackgroundStyle {
        didSet { if backgroundStyle != oldValue { update() } }
    }

    /// A row shows and does nothing of its own, so a click is the table's.
    override func hitTest(_ point: NSPoint) -> NSView? {
        super.hitTest(point) == nil ? nil : self
    }

    override func layout() {
        super.layout()
        if bounds.width != measured { measure(bounds.width) }
        host?.view.frame = bounds
    }

    private func update() {
        guard let content else { return }
        let root = SwiftRowContent(content: content, isEmphasized: backgroundStyle == .emphasized)
        if let host {
            host.rootView = root
        } else {
            let made = NSHostingController(rootView: root)
            made.sizingOptions = []
            made.view.frame = bounds
            addSubview(made.view)
            host = made
        }
    }

    private func measure(_ width: CGFloat) {
        guard let host, width > 0 else { return }
        measured = width
        let fit = host.sizeThatFits(in: CGSize(width: width, height: 10_000))
        height.constant = max(24, fit.height.rounded(.up))
        height.priority = NSLayoutConstraint.Priority(999)
        height.isActive = true
    }
}

struct SwiftRowContent<Content: View>: View {
    let content: Content
    let isEmphasized: Bool

    var body: some View {
        content
            .frame(maxWidth: .infinity, alignment: .leading)
            // The room that `Table` leaves above and below what a row shows.
            .padding(.vertical, 4)
            .environment(\.backgroundProminence, isEmphasized ? .increased : .standard)
    }
}
