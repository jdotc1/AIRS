import AppKit
import SwiftUI
import XCTest
@testable import AIRSCore
@testable import AIRSApp

/// The table behind the Functions and the Constants list.
@MainActor
final class SwiftRowTableTests: XCTestCase {
    private struct Line {
        var name: String
        var isHeader = false
        var lines = 1
    }

    private var chosen: [String?] = []

    private func list(_ lines: [Line], version: Int, selection: String? = nil) -> SwiftRowTable<String, AnyView> {
        SwiftRowTable(
            version: version, count: lines.count, id: { lines[$0].name },
            index: { name in lines.firstIndex { $0.name == name } }, isSelectable: { !lines[$0].isHeader },
            selection: selection, reveals: 0, choose: { self.chosen.append($0) }
        ) { row in
            AnyView(VStack(alignment: .leading, spacing: 0) {
                ForEach(0..<lines[row].lines, id: \.self) { _ in Text(lines[row].name) }
            })
        }
    }

    private func mount(_ table: SwiftRowTable<String, AnyView>)
        -> (SwiftRowTable<String, AnyView>.Coordinator, NSTableView, NSWindow) {
        let coordinator = table.makeCoordinator()
        let scroll = coordinator.make()
        // A window that is never ordered in gives the table a size.
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 320, height: 500),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = scroll
        window.layoutIfNeeded()
        return (coordinator, coordinator.table!, window)
    }

    private let lines = [Line(name: "header", isHeader: true), Line(name: "one"), Line(name: "two", lines: 2),
                         Line(name: "three", lines: 3)]

    func testANewSetOfRowsIsLoadedAndTheSelectionStaysOnItsRow() {
        let (coordinator, table, window) = mount(list(lines, version: 1, selection: "two"))
        defer { window.close() }
        XCTAssertEqual(table.numberOfRows, 4)
        XCTAssertEqual(table.selectedRow, 2)
        // The same version is not loaded again, whatever the rows are.
        coordinator.apply(list(Array(lines.prefix(3)), version: 1, selection: "two"))
        XCTAssertEqual(table.numberOfRows, 4)
        coordinator.apply(list([lines[2], lines[3]], version: 2, selection: "two"))
        XCTAssertEqual(table.numberOfRows, 2)
        XCTAssertEqual(table.selectedRow, 0)
        // A filter that hides the row takes the highlight away and says nothing to the model.
        coordinator.apply(list([lines[1]], version: 3, selection: "two"))
        XCTAssertEqual(table.selectedRow, -1)
        coordinator.apply(list(lines, version: 4, selection: "two"))
        XCTAssertEqual(table.selectedRow, 2)
        XCTAssertTrue(chosen.isEmpty)
    }

    func testEachKindOfRowHasItsOwnHeightAndAHeaderTakesNoSelection() {
        let (coordinator, table, window) = mount(list(lines, version: 1))
        defer { window.close() }
        let heights = (0..<4).map { row -> CGFloat in
            _ = table.view(atColumn: 0, row: row, makeIfNecessary: true)
            table.layoutSubtreeIfNeeded()
            return table.rect(ofRow: row).height
        }
        XCTAssertGreaterThanOrEqual(heights[1], 24)
        XCTAssertGreaterThan(heights[2], heights[1])
        XCTAssertGreaterThan(heights[3], heights[2])
        XCTAssertFalse(coordinator.tableView(table, shouldSelectRow: 0))
        XCTAssertTrue(coordinator.tableView(table, shouldSelectRow: 1))
    }

    func testAPersonsSelectionReachesTheModelAfterTheTableHasFinished() async {
        let (coordinator, table, window) = mount(list(lines, version: 1))
        defer { window.close() }
        table.selectRowIndexes(IndexSet(integer: 3), byExtendingSelection: false)
        XCTAssertTrue(chosen.isEmpty, "Not from inside the table's own call")
        for _ in 0..<10 { await Task.yield() }
        XCTAssertEqual(chosen, ["three"])
        withExtendedLifetime(coordinator) {}
    }

    /// The cells host SwiftUI views, which must leave a click to the table.
    func testAClickOnARowsTextIsTheTables() {
        let (coordinator, table, window) = mount(list(lines, version: 1))
        defer { window.close() }
        for row in 0..<4 {
            _ = table.view(atColumn: 0, row: row, makeIfNecessary: true)
            table.layoutSubtreeIfNeeded()
            let point = table.convert(NSPoint(x: 22, y: table.rect(ofRow: row).midY), to: nil)
            XCTAssertTrue(window.contentView?.hitTest(point) === table, "row \(row)")
        }
        withExtendedLifetime(coordinator) {}
    }

    func testOnlyTheRowsOnScreenAreMadeForALargeList() {
        var made = Set<Int>()
        let table = SwiftRowTable(
            version: 1, count: 60_000, id: { $0 }, index: { $0 }, isSelectable: { _ in true }, selection: nil,
            reveals: 0, choose: { _ in }) { row -> Text in made.insert(row); return Text("row") }
        let coordinator = table.makeCoordinator()
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 320, height: 500),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = coordinator.make()
        window.layoutIfNeeded()
        defer { window.close() }
        XCTAssertEqual(coordinator.table?.numberOfRows, 60_000)
        XCTAssertLessThan(made.count, 500)
    }

    func testFilteringThePagesChangesWhatTheTableHolds() async throws {
        let folder = SwiftMetadataPageFixtures.folder("swift-static-data/images")
        let slice = try SwiftMetadataFile.load(folder.appendingPathComponent("strings-o.macho"), architecture: nil)
        let model = SwiftDataModel()
        await model.load(try SwiftStaticDataReader().read(slice.bytes), slice: slice)
        await model.waitUntilSettled()
        let session = SwiftSession()
        session.fileName = "strings-o.macho"
        session.data = .read(try SwiftStaticDataReader().read(slice.bytes))
        let host = NSHostingView(rootView: SwiftDataPage(session: session, model: model))
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 980, height: 750),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.isReleasedWhenClosed = false
        window.contentView = host
        defer { window.contentView = nil; window.close() }
        func table(_ view: NSView) -> NSTableView? {
            (view as? NSTableView) ?? view.subviews.lazy.compactMap(table).first
        }
        func settle() async throws {
            await model.waitUntilSettled()
            for _ in 0..<6 {
                host.layoutSubtreeIfNeeded()
                try await Task.sleep(for: .milliseconds(60))
            }
        }
        try await settle()
        let all = model.lines.count
        XCTAssertEqual(table(host)?.numberOfRows, all)
        let row = try XCTUnwrap(model.groups.last?.rows.last)
        model.selection = row.id
        try await settle()
        XCTAssertEqual(table(host)?.selectedRow, model.lines.number(of: .row(row.id)))
        model.filter = row.title
        try await settle()
        XCTAssertLessThanOrEqual(model.lines.count, all)
        XCTAssertEqual(table(host)?.numberOfRows, model.lines.count)
        XCTAssertEqual(table(host)?.selectedRow, model.lines.number(of: .row(row.id)))
        model.filter = ""
        try await settle()
        XCTAssertEqual(table(host)?.numberOfRows, all)
        XCTAssertEqual(table(host)?.selectedRow, model.lines.number(of: .row(row.id)))
    }
}
