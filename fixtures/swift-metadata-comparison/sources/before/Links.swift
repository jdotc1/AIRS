// Who conforms to what.

public struct Canvas: Drawable, Loadable, Resettable {
    public func draw() {}
    public func load() {}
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

public struct Buoy {
    var depth: Int
    public func draw() {}
    public func erase() {}
}

public struct Beacon: Named {
    public var name: String { "light" }
}

public struct Tray<Element> { var items: [Element] }
extension Tray: Exporting {
    public func export() {}
}

public struct Stack<Element> { var items: [Element] }
extension Stack: Exporting where Element: Exporting {
    public func export() {}
}

public struct Chart { var rows: Int }
extension Chart: Exporting {
    public func export() {}
}

public struct Shelf: Catalog {
    public func first() -> String? { nil }
}

public struct Account: Sized {
    public typealias Value = Int
}

public struct Gauge: Measured {
    public typealias Unit = Double
}

public struct Directory: Indexed {
    public typealias Key = String
}
