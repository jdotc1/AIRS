import ClassBase
import Foundation

public final class Closed {
    var count: Int = 3
    let name: String = "closed"
    var pair: (Int, Int) = (1, 2)
    public init() {}
    public func total() -> Int { count + name.count + pair.0 }
    deinit { print(name) }
}

open class Shape {
    public var sides: Int
    public var label: String = "shape"
    public init(sides: Int) { self.sides = sides }
    open func area() -> Double { 0 }
    open func describe() -> String { label }
    open class func make() -> Shape { Shape(sides: 0) }
}

public class Square: Shape {
    public var side: Double = 2
    public init() { super.init(sides: 4) }
    public override func area() -> Double { side * side }
    public override class func make() -> Shape { Square() }
}

@objc public protocol Shown {
    var title: String { get }
    func show(_ times: Int)
    @objc optional func hide()
}

public class Panel: NSObject, Shown {
    @objc public var title: String = "panel"
    @objc public var width: Int = 10
    var hidden: Bool = false
    @objc public func show(_ times: Int) { width += times }
    @objc public class func standard() -> Panel { Panel() }
    public override var description: String { title }
}

public class Child: Resilient {
    var extra: Int = 2
    public override func read() -> Int { extra }
}

public class Box<Element> {
    var item: Element
    public init(_ item: Element) { self.item = item }
}

public class IntBox: Box<Int> {
    public var tag: Int = 7
    public init() { super.init(1) }
}
