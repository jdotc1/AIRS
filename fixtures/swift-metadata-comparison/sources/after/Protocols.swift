// What the parts of the atlas can do.

public protocol Tagged {}

public protocol Named { var name: String { get } }
extension Named {
    // A new method that is not a requirement.
    public func describe() -> String { name }
}

public protocol Drawable {
    func draw()
    func erase()  // a requirement added
}

public protocol Loadable {
    func load() async  // made async
}

public protocol Resettable {
    func reset()
}
extension Resettable {
    public func reset() {}  // a default for an old requirement
}

public protocol Observer: AnyObject {  // class-bound
    func observe()
}

public protocol Searchable: Equatable {}  // inherits now

public protocol Adjustable {
    var level: Int { get set }  // also settable
}

public protocol Exporting {
    func export()
    func preview()  // a requirement added with a default
}
extension Exporting {
    public func preview() {}
}

public protocol Rendering {  // added; Archivable is gone
    func render()
}

public protocol Catalog {
    associatedtype Item  // renamed from Entry
    func first() -> Item?
}

public protocol Sized {
    associatedtype Value
}

public protocol Measured {
    associatedtype Unit = Int  // a default added
}

public protocol Indexed {
    associatedtype Key: Hashable  // a constraint added
}
