// What the parts of the atlas can do.

public protocol Tagged {}

public protocol Named { var name: String { get } }

public protocol Drawable {
    func draw()
}

public protocol Loadable {
    func load()
}

public protocol Resettable {
    func reset()
}

public protocol Observer {
    func observe()
}

public protocol Searchable {}

public protocol Adjustable {
    var level: Int { get }
}

public protocol Exporting {
    func export()
}

public protocol Archivable {
    func archive()
}

public protocol Catalog {
    associatedtype Entry
    func first() -> Entry?
}

public protocol Sized {
    associatedtype Value
}

public protocol Measured {
    associatedtype Unit
}

public protocol Indexed {
    associatedtype Key
}
