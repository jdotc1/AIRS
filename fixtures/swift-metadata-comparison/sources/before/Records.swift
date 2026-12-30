// Cases and generic records.

public enum Terrain {
    case plain
    case hill
}

public enum Signal {
    case clear
    case warning
    case closed
}

public enum Trail {
    case end
    case leg(Int)
}

public enum Season {
    case spring
    case summer
    case autumn
    case winter
}

public enum Reading {
    case coarse(Int32)
    case fine(Int16)
}

public enum Mode {
    case day
    case night
    case dusk
}

public struct Grid<Cell> { var cells: [Cell] }

public struct Cluster<Item> { var count: Int }

public struct Ring { var start: Int }

public struct Index<Key> { var count: Int }

public struct Ticket { var serial: Int }

public struct Crate<Item: ~Copyable>: ~Copyable { var item: Item }
