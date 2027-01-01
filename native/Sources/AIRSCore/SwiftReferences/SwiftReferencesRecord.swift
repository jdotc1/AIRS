import Foundation

/// An address of a record or of its target. Sums of an address of the image and a distance or an addend can lie
/// below zero or above 2^64 - 1, and the document states them as they are.
typealias SRAddress = Int128

func srHex(_ address: SRAddress) -> String { "0x" + String(address, radix: 16) }

enum SRClass { case value, reference, zero, notRead }

struct SRClaim {
    let offset: Int, width: Int
    let claim: SRClass
}

struct SRAuth {
    let key: String
    let diversity: Int
    let addressDiversity: Bool
}

/// The facts of §3 that a row states beside its place.
struct SRFacts {
    var tag: Int64?
    var address: SRAddress?
    /// The slot has a symbol, which may be empty: the document then leaves the key out.
    var symbol: String?
    var slot: SRAddress?
    var addend: SRAddress?
    var high8: Int?
    var auth: SRAuth?
    /// §3.1: who an import is taken from.
    var ordinal: Int128?
    var library: String?
    var weak = false
    var ordinalOutOfRange = false
}

struct SRRow {
    let offset: Int, width: Int
    let form: String
    var facts: SRFacts
    var targetRecord: SRAddress?
    var targetOffset: SRAddress?
}

/// §1: one record while it is read. The layout claims its bytes; what nobody claims is not read.
final class SRRecord {
    let address: SRAddress
    let kind: SRKind
    var end: SRAddress?
    var alignment = 4
    /// The bytes claimed so far end here, from `address`.
    var length = 0
    var claimed: [SRClaim] = []
    var rows: [Int: SRRow] = [:]
    var reasons: Set<String> = []
    // What the records that lead here say. A record of a late kind is read when all of them have.
    /// Of a witness table: the descriptors that name it.
    var conformances: Set<SRAddress> = []
    /// Of a value witness table: whether each that leads to it is of an enum, and whether the runtime fills it.
    var enums: Set<Bool> = []
    var runtimeFills = false
    /// Of the extra data of a pattern: the numbers of words stated.
    var words: Set<Int> = []
    /// Where in the extra data of a pattern a `class_ro_t` stands, in words.
    var classData: Set<Int> = []
    /// Of class metadata: its address point, the bytes in front of it and the size, as the descriptor states.
    var metadata: (point: SRAddress, before: Int, size: Int)?
    /// Of Objective-C data: a Swift class's, and whether the runtime fills it.
    var ofSwift = false
    var objcFills = false
    /// Of an ivar offset variable: the widths that the ivar lists say.
    var widths: Set<Int> = []
    /// §2.13: what its values hold for.
    var relies: Set<String> = []
    var done = false

    init(_ address: SRAddress, _ kind: SRKind) {
        self.address = address
        self.kind = kind
    }

    func noEnd(_ why: String) { reasons.insert("noEnd:" + why) }

    /// The ranges of one class, adjacent ones joined.
    func merged(_ wanted: SRClass) -> [(offset: Int, width: Int)] {
        var found: [(offset: Int, width: Int)] = []
        for one in sortedClaims() where one.claim == wanted {
            if let last = found.last, last.offset + last.width == one.offset {
                found[found.count - 1].width += one.width
            } else {
                found.append((one.offset, one.width))
            }
        }
        return found
    }

    func sortedClaims() -> [SRClaim] {
        claimed.sorted { ($0.offset, $0.width) < ($1.offset, $1.width) }
    }
}

/// What a record rests on: the image, a root of the consumer (§1.1), or the layout of a gap (§2.23).
enum SRLevel: Int { case stated, given, gap }

/// A gap between context descriptors that is not read as descriptors.
struct SRDeclinedGap {
    let address: SRAddress, size: SRAddress
    let reason: String
}

/// A given root that cannot be a record.
struct SRDeclinedRoot {
    let address: SRAddress
    let kind: String, reason: String
}

/// A range of a section that belongs to no record.
struct SRGap {
    let address: SRAddress, size: SRAddress
    let zero: Bool
}

struct SRSectionCover {
    let section: String
    let address: SRAddress, size: SRAddress
    let uncovered: [SRGap]
}
