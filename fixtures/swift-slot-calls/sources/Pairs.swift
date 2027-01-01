// Targets and contexts read by two single loads, and value witness calls on types that a call returned.

public final class Callbacks {
    public var onStart: (() -> Void)?
    public var onStop: ((Int) -> Void)?
    public var table: [() -> Void] = []

    public let onDone: (() -> Void)?
    public init(_ done: (() -> Void)?) {
        onDone = done
    }

    @inline(never) public func finish() {
        onDone?()
    }

    @inline(never) public func start() {
        onStart?()
    }

    @inline(never) public func stop(_ code: Int) {
        if let closure = onStop {
            closure(code)
        }
    }

    @inline(never) public func runAll() {
        for closure in table {
            closure()
        }
    }
}

public final class First {
    public init() {}
    public func touch() {}
}

public final class Second {
    public var value = 0
    public init() {}
}

// Two neighbouring optional objects, one of them the receiver: no pair of a function value.
open class Neighbours {
    public var left: First?
    public var right: Second?
    public init() {}

    @inline(never) public func use(_ sink: (First?, Second?) -> Void) {
        sink(left, right)
    }

    @inline(never) open func method() {}

    @inline(never) public func callMethod() {
        method()
        method()
    }
}

public struct Handler {
    public var function: @convention(c) (UnsafeMutableRawPointer?) -> Void
    public var data: UnsafeMutableRawPointer?
    public init(function: @escaping @convention(c) (UnsafeMutableRawPointer?) -> Void, data: UnsafeMutableRawPointer?) {
        self.function = function
        self.data = data
    }

    @inline(never) public func fire() {
        function(data)
    }
}

public protocol Holder {
    associatedtype Element
    var element: Element { get }
    var other: Element { get }
}

// The type of the element is what a runtime function returns.
@inline(never) public func swapElements<H: Holder>(_ a: H, _ b: H, _ out: inout [H.Element]) {
    var first = a.element
    let second = b.other
    out.append(first)
    first = second
    out.append(first)
}

// The metadata comes from an accessor that is passed in: nothing says what is called.
@inline(never) public func held<T>(_ value: T?, _ pick: (T) -> T) -> T? {
    guard let value else { return nil }
    return pick(value)
}

// The same closure as a constant and as a variable property, optional and not, of a class and of a struct.
public final class Fields {
    public let fixed: (Int) -> Void
    public var changing: (Int) -> Void
    public let maybeFixed: ((Int) -> Void)?
    public var maybeChanging: ((Int) -> Void)?

    public init(_ closure: @escaping (Int) -> Void) {
        fixed = closure
        changing = closure
        maybeFixed = closure
        maybeChanging = closure
    }

    @inline(never) public func callFixed(_ value: Int) -> Int {
        fixed(value)
        return value
    }

    @inline(never) public func callChanging(_ value: Int) -> Int {
        changing(value)
        return value
    }

    @inline(never) public func callMaybeFixed(_ value: Int) -> Int {
        maybeFixed?(value)
        return value
    }

    @inline(never) public func callMaybeChanging(_ value: Int) -> Int {
        maybeChanging?(value)
        return value
    }
}

public struct Values {
    public let fixed: (Int) -> Void
    public var maybe: ((Int) -> Void)?

    public init(_ closure: @escaping (Int) -> Void) {
        fixed = closure
        maybe = closure
    }

    @inline(never) public func call(_ value: Int) -> Int {
        fixed(value)
        maybe?(value)
        return value
    }
}

// A method through a witness table: x20 is the receiver, no context of a function value.
public protocol Sink: AnyObject {
    func take(_ value: Int)
}

public final class Owner {
    public var sink: any Sink
    public var other: AnyObject
    public init(_ sink: any Sink, _ other: AnyObject) {
        self.sink = sink
        self.other = other
    }

    @inline(never) public func send(_ value: Int) -> Int {
        sink.take(value)
        return value
    }
}
