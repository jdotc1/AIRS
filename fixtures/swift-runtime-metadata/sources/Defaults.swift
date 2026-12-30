// A resilient protocol with defaults: built with library evolution. Compiled only, never run.

public protocol Root {
    associatedtype Seed
    func seed() -> Seed
}

public protocol Producer: Root {
    associatedtype Item = Int
    associatedtype Key: Hashable = String
    associatedtype Bag: Collection = [Item]
    associatedtype Pair = (Key, Item?)

    func accept(_ item: Item)
    var label: String { get }
    init()
    static var count: Int { get }
}

extension Producer {
    public func accept(_ item: Item) {}
    public var label: String { "producer" }
    public init() { self.init() }
    public static var count: Int { 0 }
}

public struct Minimal: Producer {
    public init() {}
    public func seed() -> Int { 0 }
}

@frozen public struct Fixed {
    public var width: Int
    public var height: Int
}

public struct Flexible {
    public var width: Int
    public var label: String
}

@frozen public enum FixedChoice {
    case none
    case some(Fixed)
}

public enum Choice {
    case flexible(Flexible)
    case neither
}
