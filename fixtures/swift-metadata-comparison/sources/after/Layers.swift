// Layers of the map.

public class Layer {}
public class Surface {}

public final class Overlay: Surface {}  // another superclass

public final class Marker {}  // no superclass

public final class Router { var hops: [Int] = [] }  // retyped

public final class Relay { weak var target: AnyObject? }  // now weak

public actor Dispatcher {  // was a class
    var pending: [Int] = []
    public func push(_ value: Int) { pending.append(value) }
}

private struct Cursor: Tagged { var column: String }
private struct Cache {
    var size: Int
    var cost: Int  // added
}
private struct Buffer { var head: Int }  // exchanged with the other file
// Scratch is gone from this file.

// Uses the private types, so that an optimized build keeps them.
public func layerNotes() -> [Any] { [Cursor(column: ""), Cache(size: 0, cost: 0), Buffer(head: 0)] }
