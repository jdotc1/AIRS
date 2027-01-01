// The value witnesses of Joined.swift in functions that §5.5 does not read, so that the joined word alone proves them.
// Meeting.s holds 32-bit words that lead into two of the functions. In large images such words occur by chance, and
// then §5.5 does not read the function.
import Foundation

// Its value witnesses that read and store an enum tag ask for the type of each optional field on its own path, and all
// paths meet before one shared jump into the value witness table.
public struct Record {
    public var id: UUID?
    public var place: URL?
    public var day: Date?
    public var other: UUID?
    public var last: Date?
}

public final class Box {
    public let id: UUID
    public init(id: UUID) { self.id = id }
}

@inline(never) public func same(_ one: UUID?, _ other: UUID) -> Bool { one == other }

// One path marks the optional as full and the other as empty, and both meet before one call.
public func identifiers(_ maybe: Box?, _ box: Box) -> Bool { same(maybe?.id, box.id) }
