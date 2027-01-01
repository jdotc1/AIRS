public protocol Shape { func sides() -> Int }
public struct Square: Shape { public func sides() -> Int { 4 } }

// One result, several, and one that depends on the generic arguments and their conditions.
public func one() -> some Shape { Square() }
public func several() -> (some Shape, some Shape) { (Square(), Square()) }
public func generic<T: Shape & Equatable>(_ value: T) -> some Shape { value }

// A result inside a private type, and inside an extension with conditions.
private struct Hidden {
    var shape: some Shape { Square() }
}
public struct Box<Element> {
    let element: Element
}
extension Box where Element: Shape {
    public var shape: some Shape { element }
    public func pair<U: Shape>(_ other: U) -> (some Shape, some Shape) { (element, other) }
}

// Conformances whose associated types are the results, so that names lead to the descriptors.
public protocol Drawing {
    associatedtype Body: Shape
    var body: Body { get }
}
public struct Picture: Drawing {
    public var body: some Shape { Square() }
}
public struct Framed<Content: Shape>: Drawing {
    let content: Content
    public var body: some Shape { content }
}
private struct Private: Drawing {
    var body: some Shape { Square() }
}
extension Box: Drawing where Element: Shape {
    public var body: some Shape { element }
}

public func used() -> Int {
    let box = Box(element: Square())
    return Hidden().shape.sides() + Private().body.sides() + box.shape.sides() + box.pair(Square()).0.sides()
        + one().sides() + generic(Both()).sides() + several().1.sides()
}
struct Both: Shape, Equatable { func sides() -> Int { 1 } }

// A type declared in the extension: its parent is the extension's context.
extension Box where Element: Shape {
    public struct Inner { public let element: Element }
}
