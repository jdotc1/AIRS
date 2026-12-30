// Places of a small atlas. Compiled only, never run.
import Darwin

public struct Sextant { var angle: Double }

public struct Waypoint: Named {
    public var name: String { "stop" }
    var order: Int
}

public struct Journey {
    var stop: Waypoint
    var legs: Int
}

public struct Landmark {
    var title: String
    var height: Int
}

public struct Coordinate {
    var latitude: Double
    var longitude: Double
}

public struct Legend {
    var title: String
    var scale: Int
    var note: String
}

public struct Margin {
    var inset: Int
    var color: Int
}

public struct Scale { var ratio: Int }

public struct Bounds {
    var north: Double
    var south: Double
    var east: Double
    var west: Double
}

public struct Stamp {
    let issued: Int
    var count: Int
}

public struct Voyage { var distance: Int }

private struct Cursor: Tagged { var line: Int }
private struct Cache { var hits: Int }
private struct Buffer { var head: Int }
private struct Scratch { var first: Int }

// Uses the private types, so that an optimized build keeps them.
public func placeNotes() -> [Any] { [Cursor(line: 0), Cache(hits: 0), Buffer(head: 0), Scratch(first: 0)] }
