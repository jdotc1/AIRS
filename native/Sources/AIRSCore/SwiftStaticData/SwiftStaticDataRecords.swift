import Foundation

/// A section whose bytes records can lie in (contract §2).
struct SDPlace {
    let address: UInt64
    let end: UInt64
    let name: String
    let inText: Bool
    let writable: Bool
    /// The memory range of the segment, and where its file-backed part ends.
    let segmentEnd: UInt64
    let fileEnd: UInt64
}

/// The data places, the code, the names and the captures of an image.
struct SDPlaces {
    /// In load-command order.
    private(set) var all: [SDPlace] = []
    private(set) var names: SDPlace?
    private(set) var captures: SDPlace?
    private(set) var code: (address: UInt64, end: UInt64)?
    private(set) var codeWritable = false
    /// The strings, which are no data place (§2).
    private(set) var strings: (range: Range<UInt64>, writable: Bool)?
    static let stringsName = "__TEXT,__cstring"
    /// The positions in `all`, by address, for the search.
    private var ordered: [Int32] = []
    /// The reference places, by address. They are no data places (§2).
    private(set) var references: [SDReferencePlace] = []

    init(_ image: SMImage, _ work: inout SMWork) throws {
        let text = Array("__TEXT".utf8)
        let inText = Set(["__const", "__constg_swiftt", "__swift5_typeref", "__swift5_capture"].map { Array($0.utf8) })
        let elsewhere = Set(["__const", "__data", "__bss", "__common"].map { Array($0.utf8) })
        let writable = Self.writableSegments(image)
        var seen = Set<[UInt8]>()
        strings = image.literalStrings.map { ($0.range, writable[$0.segment]) }
        for section in image.sections {
            let isText = section.segmentName == text
            let first = isText && seen.insert(section.name).inserted
            let end = section.address.addingReportingOverflow(section.size)
            if first && section.name == Array("__text".utf8) {
                code = (section.address, end.overflow ? .max : end.partialValue)
                codeWritable = writable[section.segment]
            }
            guard (isText ? inText : elsewhere).contains(section.name), section.size > 0, !end.overflow else { continue }
            let segment = image.segments[section.segment]
            guard section.address >= segment.address, section.address - segment.address <= segment.size,
                  section.size <= segment.size - (section.address - segment.address) else { continue }
            let index = following(section.address)
            guard index == 0 || all[Int(ordered[index - 1])].end <= section.address,
                  index == ordered.count || end.partialValue <= all[Int(ordered[index])].address else { continue }
            try work.add(64 + ordered.count / 16)
            let segmentEnd = segment.address.addingReportingOverflow(segment.size)
            let fileEnd = segment.address.addingReportingOverflow(segment.fileSize)
            let place = SDPlace(
                address: section.address, end: end.partialValue,
                name: Self.escaped(section.segmentName) + "," + Self.escaped(section.name), inText: isText,
                writable: writable[section.segment], segmentEnd: segmentEnd.overflow ? .max : segmentEnd.partialValue,
                fileEnd: fileEnd.overflow ? .max : fileEnd.partialValue)
            ordered.insert(Int32(all.count), at: index)
            all.append(place)
            if first && section.name == Array("__swift5_typeref".utf8) { names = place }
            if first && section.name == Array("__swift5_capture".utf8) { captures = place }
        }
        // After the data places, under the same conditions.
        for section in image.sections where section.segmentName != text && section.size > 0 {
            guard let kind = SDReferencePlace.Section.allCases.first(where: { section.name == Array($0.rawValue.utf8) })
            else { continue }
            let end = section.address.addingReportingOverflow(section.size)
            let segment = image.segments[section.segment]
            guard !end.overflow, section.address >= segment.address,
                  section.address - segment.address <= segment.size,
                  section.size <= segment.size - (section.address - segment.address) else { continue }
            let data = following(section.address), index = referencesFollowing(section.address)
            guard data == 0 || all[Int(ordered[data - 1])].end <= section.address,
                  data == ordered.count || end.partialValue <= all[Int(ordered[data])].address,
                  index == 0 || references[index - 1].place.end <= section.address,
                  index == references.count || end.partialValue <= references[index].place.address else { continue }
            try work.add(64 + references.count / 16)
            let segmentEnd = segment.address.addingReportingOverflow(segment.size)
            let fileEnd = segment.address.addingReportingOverflow(segment.fileSize)
            references.insert(.init(section: kind, place: SDPlace(
                address: section.address, end: end.partialValue,
                name: Self.escaped(section.segmentName) + "," + Self.escaped(section.name), inText: false,
                writable: writable[section.segment], segmentEnd: segmentEnd.overflow ? .max : segmentEnd.partialValue,
                fileEnd: fileEnd.overflow ? .max : fileEnd.partialValue)), at: index)
        }
    }

    /// The position of the first reference place that starts after `address`.
    private func referencesFollowing(_ address: UInt64) -> Int {
        var low = 0, high = references.count
        while low < high {
            let middle = (low + high) / 2
            if references[middle].place.address <= address { low = middle + 1 } else { high = middle }
        }
        return low
    }

    /// The reference place that holds `address`.
    func reference(holding address: UInt64) -> SDReferencePlace? {
        let index = referencesFollowing(address)
        guard index > 0, address < references[index - 1].place.end else { return nil }
        return references[index - 1]
    }

    /// The position in `ordered` of the first data place that starts after `address`.
    private func following(_ address: UInt64) -> Int {
        var low = 0, high = ordered.count
        while low < high {
            let middle = (low + high) / 2
            if all[Int(ordered[middle])].address <= address { low = middle + 1 } else { high = middle }
        }
        return low
    }

    /// The data place that holds `address`.
    func holding(_ address: UInt64) -> SDPlace? {
        let index = following(address)
        guard index > 0 else { return nil }
        let place = all[Int(ordered[index - 1])]
        return address < place.end ? place : nil
    }

    /// Writable at first and not made read-only once the image is loaded, for each segment command.
    private static func writableSegments(_ image: SMImage) -> [Bool] {
        var found: [Bool] = []
        var offset = 32
        for _ in 0..<Int(image.u32(file: 16)) {
            if image.u32(file: offset) == 0x19 {
                found.append(image.u32(file: offset + 60) & 2 != 0 && image.u32(file: offset + 68) & 0x10 == 0)
            }
            offset += Int(image.u32(file: offset + 4))
        }
        return found
    }

    /// A segment or section name as M §3 writes it.
    private static func escaped(_ name: [UInt8]) -> String {
        name.map { byte in
            byte >= 0x21 && byte <= 0x7e && byte != 0x2c && byte != 0x25
                ? String(UnicodeScalar(byte)) : String(format: "%%%02x", byte)
        }.joined()
    }
}

/// What a recognized record refers to directly: `offset` bytes into it.
struct SDLink {
    let offset: UInt64
    let role: String
    /// nil when the reference names a symbol.
    let target: UInt64?
    var symbol: String?
    var width = 4
    var form = "relative"
    var indirect = false
    var tag: Int?
    var slot: UInt64?
    /// Set where the role alone states the kind of the target.
    var targetKind: String?
    /// Why the pointer slot does not resolve.
    var declined: String?
}

/// A record that §5 recognizes, before the records are compared.
struct SDCandidate {
    let address: UInt64
    let end: UInt64
    let kind: String
    var links: [SDLink] = []
    var components: [SwiftStaticData.Component] = []
    /// The flags of an existential type shape and the counts of its signatures.
    var flags: UInt32?
    var signatures: [SwiftStaticData.Signature] = []
    /// The two counts of a generic environment.
    var parameters: Int?
    var requirements: Int?
    /// What the flags and the trailing parts of a conformance descriptor say.
    var traits: [String] = []
    var packs: Int?
    var witnesses: Int?
    var instantiation: SwiftStaticData.Instantiation?
    /// For a static object or a type layout, which its recognition states in full.
    var provenBy: [UInt64] = []
    var addressPoint: UInt64?
    var count: Int?
    var stride: UInt64?
    var element: String?
    var size: UInt64?
    var extraInhabitants: Int?
    /// Of a string literal.
    var ascii = false
    /// Of a jump table and an async function pointer.
    var anchor: UInt64?
    var shift: Int?
    var signed = false
    var clamped = false
    var bounded = false
    var contextSize: Int?
    /// Of a selector reference.
    var selector: String?
}

/// Recognition of the records that the bytes alone decide.
struct SDShapes {
    let image: SMImage
    let places: SDPlaces
    /// Every address with a fixup, in order.
    private let fixed: [UInt64]
    private var nameLengths: [UInt64: Int?] = [:]
    /// Whether a name without symbolic references starts at an address.
    var plainNames: [UInt64: Bool] = [:]

    init(image: SMImage, places: SDPlaces, slots: [UInt64]) {
        self.image = image
        self.places = places
        fixed = slots.sorted()
    }

    /// The bytes of the name at `address`, without its zero byte; nil when no name starts there.
    mutating func nameLength(_ address: UInt64, _ resolver: inout SMResolver) throws -> Int? {
        if let cached = nameLengths[address] { return cached }
        var found: Int?
        if let names = places.names, address >= names.address, address < names.end {
            do {
                _ = try resolver.scan(address)
                var at = address
                while true {
                    let byte = try image.byte(at)
                    if byte == 0 { break }
                    at = try SMImage.add(at, (0x01...0x17).contains(byte) ? 5 : 1)
                }
                if at > address && at < names.end { found = Int(at - address) }
            } catch is SMDeclined {}
        }
        nameLengths[address] = .some(found)
        return found
    }

    /// The bytes of the metadata source at `address`, without its zero byte.
    mutating func sourceLength(_ address: UInt64, _ resolver: inout SMResolver) throws -> Int? {
        guard let names = places.names, address >= names.address, address < names.end else { return nil }
        var at = address
        while at < names.end, image.isMapped(at, 1) {
            let byte = try image.byte(at)
            try resolver.work.add(1)
            if byte == 0 { return at > address ? Int(at - address) : nil }
            guard byte >= 0x21 && byte <= 0x7e else { return nil }
            at += 1
        }
        return nil
    }

    /// The target of a direct reference; nil for a null one and one that cannot be read.
    func direct(_ field: UInt64) -> UInt64? {
        guard let word = try? image.word(field), word != 0 else { return nil }
        return try? SMImage.add(field, Int(Int32(bitPattern: word)))
    }

    /// `typeNameReference` or `selfNamedTypeCell` at `address`.
    mutating func pair(at address: UInt64, _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard address % 8 == 0, let place = places.holding(address), place.end - address >= 8,
              image.isMapped(address, 8), !place.inText || place.name == "__TEXT,__const",
              let target = direct(address), let length = try nameLength(target, &resolver),
              Int(Int32(bitPattern: try image.word(address + 4))) == (place.inText ? length : -length)
        else { return nil }
        return SDCandidate(address: address, end: address + 8,
                           kind: place.inText ? "typeNameReference" : "selfNamedTypeCell",
                           links: [.init(offset: 0, role: "name", target: target)])
    }

    /// Eight bytes that may be a type name cell: zero, aligned, in one data place outside `__TEXT`.
    func isZeroCell(_ address: UInt64) -> Bool {
        guard address % 8 == 0, let place = places.holding(address), !place.inText, place.end - address >= 8
        else { return false }
        if image.isMapped(address, 8) { return isZero(address) }
        return address >= place.fileEnd && place.segmentEnd >= address && place.segmentEnd - address >= 8
            && !isFixed(address)
    }

    /// Whether eight mapped bytes are zero and the loader writes to none of them. The file can hold zeros for
    /// a slot that the loader binds.
    func isZero(_ address: UInt64) -> Bool { (try? image.quad(address)) == 0 && !isFixed(address) }

    /// Whether a fixup starts less than 8 bytes from `address`.
    func isFixed(_ address: UInt64) -> Bool {
        var low = 0, high = fixed.count
        while low < high {
            let middle = (low + high) / 2
            if fixed[middle] < address, address - fixed[middle] >= 8 { low = middle + 1 } else { high = middle }
        }
        return low < fixed.count && (fixed[low] <= address || fixed[low] - address < 8)
    }

    /// The capture descriptor that starts at `address` and takes `size` bytes; nil when a reference is not as stated.
    mutating func descriptor(at address: UInt64, captures: Int, sources: Int, size: UInt64,
                             _ resolver: inout SMResolver) throws -> SDCandidate? {
        var result = SDCandidate(address: address, end: address + size, kind: "captureDescriptor")
        for index in 0..<captures {
            let field = address + 12 + 4 * UInt64(index)
            guard let target = direct(field), try nameLength(target, &resolver) != nil else { return nil }
            result.links.append(.init(offset: field - address, role: "captureType", target: target))
        }
        for index in 0..<sources {
            let field = address + 12 + 4 * UInt64(captures) + 8 * UInt64(index)
            guard let type = direct(field), try nameLength(type, &resolver) != nil else { return nil }
            result.links.append(.init(offset: field - address, role: "sourceType", target: type))
            if try image.word(field + 4) == 0 { continue }
            guard let source = direct(field + 4), try sourceLength(source, &resolver) != nil else { return nil }
            result.links.append(.init(offset: field + 4 - address, role: "metadataSource", target: source))
        }
        return result
    }
}

enum SDOverlap {
    /// Which candidates, ordered by address, overlap another one. Two kinds at one address overlap, too.
    static func overlapping(_ candidates: [SDCandidate]) -> [Bool] {
        var result = [Bool](repeating: false, count: candidates.count)
        var reach: UInt64 = 0
        for (index, candidate) in candidates.enumerated() {
            let next = index + 1 < candidates.count ? candidates[index + 1].address : nil
            result[index] = candidate.address < reach || next.map { $0 < candidate.end } == true
            reach = max(reach, candidate.end)
        }
        return result
    }
}
