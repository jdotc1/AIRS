// Who conforms to what.

public struct Canvas: Drawable, Loadable, Resettable {
    public func draw() {}
    public func erase() {}
    public func load() async {}
    public func reset() {}
}

public final class Watcher: Observer {
    public func observe() {}
}

public struct Query: Searchable, Equatable {}

public struct Cabinet: Adjustable {
    public var level: Int {
        get { 1 }
        set {}
    }
}

public struct Buoy: Drawable {  // a conformance added
    var depth: Int
    public func draw() {}
    public func erase() {}
}

public struct Beacon {  // a conformance removed
    public var name: String { "light" }
}

public struct Tray<Element> { var items: [Element] }
extension Tray: Exporting where Element: Exporting {  // made conditional
    public func export() {}
}

public struct Stack<Element> { var items: [Element] }
extension Stack: Exporting where Element: Exporting & Hashable {  // another condition
    public func export() {}
}

public struct Chart { var rows: Int }
extension Chart: @MainActor Exporting {  // isolated to a global actor
    public func export() {}
}

public struct Shelf: Catalog {
    public func first() -> String? { nil }
}

public struct Account: Sized {
    public typealias Value = String  // another witness
}

public struct Gauge: Measured {
    public typealias Unit = Double
}

public struct Directory: Indexed {
    public typealias Key = String
}

extension Substring: @retroactive Identifiable {  // retroactive, added
    public var id: String { String(self) }
}
