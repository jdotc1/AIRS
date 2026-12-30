// Declarations that are the same in both versions.
import Darwin

public struct Origin { var x: Int; var y: Int }

public struct Path<Point: Hashable> { var points: [Point]; var closed: Bool }

public struct Blank {}

public struct Moment { var at: timeval }

public struct Token: ~Copyable { var id: Int }

public enum Heading { case north, east, south, west }

public enum Outline {
    case circle(Double)
    case polygon(Int)
    case none
}

public indirect enum Branch {
    case tip
    case fork(Branch, Branch)
}

public class Base { var id: Int = 0 }
public final class Leaf: Base { var weight: Double = 0 }

public actor Recorder { var count: Int = 0 }

public struct Panel { var width: Int }
extension Panel: @MainActor Exporting {
    public func export() {}
}

public struct Pair<Left, Right> { var left: Left; var right: Right }
extension Pair: Equatable where Left: Equatable, Right: Equatable {
    public static func == (a: Self, b: Self) -> Bool { a.left == b.left && a.right == b.right }
}

public protocol Plotting: AnyObject {
    associatedtype Mark: Hashable
    var marks: [Mark] { get }
    func plot() async throws
}

public final class Plotter: Plotting {
    public var marks: [Int] { [] }
    public func plot() async throws {}
}

public protocol Ranked: Comparable {
    static var lowest: Self { get }
}

extension Character: @retroactive Identifiable {
    public var id: Character { self }
}
