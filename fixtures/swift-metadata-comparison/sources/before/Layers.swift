// Layers of the map.

public class Layer {}
public class Surface {}

public final class Overlay: Layer {}

public final class Marker: Layer {}

public final class Router { var hops: Int = 0 }

public final class Relay { var target: AnyObject? }

public final class Dispatcher {
    var pending: [Int] = []
    public func push(_ value: Int) { pending.append(value) }
}

private struct Cursor: Tagged { var column: String }
private struct Cache { var size: Int }
private struct Buffer { var tail: String }
private struct Scratch { var second: String }

// Uses the private types, so that an optimized build keeps them.
public func layerNotes() -> [Any] { [Cursor(column: ""), Cache(size: 0), Buffer(tail: ""), Scratch(second: "")] }
