// Places of a small atlas. Compiled only, never run.
import Darwin

public struct Compass { var heading: Double }  // added; Sextant is gone

public struct Milestone: Named {  // renamed from Waypoint
    public var name: String { "stop" }
    var order: Int
}

public struct Journey {
    var stop: Milestone
    var legs: Int
}

public final class Landmark {  // was a struct
    var title: String
    var height: Int
    init(title: String, height: Int) {
        self.title = title
        self.height = height
    }
}

public struct Coordinate {
    var latitude: Double
    var longitude: Double
    var altitude: Double  // added
}

public struct Legend {
    var title: String
    var scale: Int
}

public struct Margin {
    var inset: Int
    var shade: Int  // renamed from color
}

public struct Scale { var ratio: Double }  // retyped

public struct Bounds {  // reordered
    var north: Double
    var east: Double
    var south: Double
    var west: Double
}

public struct Stamp {
    var issued: Int  // was let
    var count: Int
}

public struct Voyage {
    var distance: Int
    var departed: timespec  // an imported type that only this version uses
}

private struct Cursor: Tagged { var line: Int }
private struct Cache { var hits: Int }
private struct Buffer { var tail: String }  // exchanged with the other file
private struct Scratch { var first: Int }

// Uses the private types, so that an optimized build keeps them.
public func placeNotes() -> [Any] { [Cursor(line: 0), Cache(hits: 0), Buffer(tail: ""), Scratch(first: 0)] }
