// Cases and generic records.

public enum Terrain {
    case plain
    case hill
    case marsh  // added
}

public enum Signal {
    case clear
    case warning(Int)  // given a payload
    case closed
}

public enum Trail {
    case end
    indirect case leg(Int)  // made indirect
}

public enum Season {  // reordered
    case spring
    case autumn
    case summer
    case winter
}

public enum Reading {
    case coarse(Int64)  // a wider payload
    case fine(Int16)
}

public enum Mode {  // a case removed
    case day
    case night
}

public struct Grid<Cell, Tag> { var cells: [Cell] }  // a parameter added

public struct Cluster<each Item> { var count: Int }  // a pack

public struct Ring<let Size: Int> { var start: Int }  // a value parameter

public struct Index<Key: Hashable> { var count: Int }  // a constraint

public struct Ticket: ~Copyable { var serial: Int }  // no longer copyable

public struct Crate<Item: ~Copyable>: ~Copyable { var item: Item }
extension Crate: Copyable where Item: Copyable {}  // copyable again under a condition
