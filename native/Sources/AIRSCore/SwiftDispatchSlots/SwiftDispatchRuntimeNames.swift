import Foundation

/// §3.5: the old-style runtime name of a class, read by the grammar of the contract.
struct SSRuntimeName {
    private static let standard = Set("abdfiPpqQRrSuVv".utf8)
    private static let depthLimit = 64

    private let text: [UInt8]
    private var at = 0
    private var depth = 0
    private(set) var path: [String] = []
    private(set) var discriminator: String?
    /// The last `declared` of the path is private.
    private(set) var own = false
    private(set) var enclosing: String?

    init(_ name: String) { text = Array(name.utf8) }

    private func fail() -> SMDeclined { SMDeclined("nameGrammar") }

    mutating func parse() throws {
        guard text.allSatisfy({ $0 < 0x80 }), text.starts(with: "_Tt".utf8) else { throw fail() }
        at = 3
        let bound = take("G")
        guard take("C") else { throw fail() }
        try nominal(onPath: true)
        if bound {
            try type()
            while !take("_") { try type() }
        }
        guard at == text.count else { throw fail() }
    }

    private var peek: UInt8 { at < text.count ? text[at] : 0 }
    private var atDigit: Bool { peek >= 0x30 && peek <= 0x39 }

    private mutating func take(_ character: Unicode.Scalar) -> Bool {
        guard peek == UInt8(ascii: character) else { return false }
        at += 1
        return true
    }

    private func string(_ from: Int) -> String { String(decoding: text[from..<at], as: UTF8.self) }

    private mutating func digits() -> [UInt8] {
        let start = at
        while atDigit { at += 1 }
        return Array(text[start..<at])
    }

    private mutating func index() throws {
        _ = digits()
        guard take("_") else { throw fail() }
    }

    private mutating func identifier() throws -> String {
        let length = digits()
        guard let first = length.first, first != 0x30, length.count <= 6,
              let count = Int(String(decoding: length, as: UTF8.self)), count <= text.count - at else { throw fail() }
        let start = at
        at += count
        return string(start)
    }

    private mutating func declared(onPath: Bool) throws -> String {
        if onPath { own = peek == UInt8(ascii: "P") }
        if take("P") {
            let found = try identifier()
            if onPath {
                let bytes = Array(found.utf8)
                guard bytes.count == 33, bytes[0] == UInt8(ascii: "_"),
                      bytes.dropFirst().allSatisfy({ (0x30...0x39).contains($0) || (0x41...0x46).contains($0) }) else {
                    throw fail()
                }
                discriminator = found
            }
        } else if take("L") {
            try index()
        }
        return try identifier()
    }

    private mutating func nominal(onPath: Bool) throws {
        try context(onPath: onPath)
        let name = try declared(onPath: onPath)
        if onPath { path.append(name) }
    }

    private mutating func enter() throws {
        depth += 1
        if depth > Self.depthLimit { throw fail() }
    }

    private mutating func context(onPath: Bool) throws {
        try enter()
        let start = at
        if take("s") {
            if onPath { path.append("Swift") }
        } else if atDigit {
            let name = try identifier()
            if onPath { path.append(name) }
        } else if take("C") || take("V") || take("O") {
            try nominal(onPath: onPath)
        } else {
            _ = take("Z")
            guard take("F") else { throw fail() }
            try function(onPath: onPath)
            if onPath { enclosing = string(start) }
        }
        depth -= 1
    }

    private mutating func function(onPath: Bool) throws {
        try context(onPath: onPath)
        if take("U") {
            try index()
            try type()
        } else if take("c") || take("C") {
            try type()
        } else if !(take("d") || take("D")) {
            if !take("g") { _ = take("s") }
            _ = try declared(onPath: onPath)
            try type()
        }
    }

    private mutating func type() throws {
        try enter()
        if take("S") {
            if Self.standard.contains(peek) { at += 1 } else { try index() }
        } else if take("C") || take("V") || take("O") {
            try nominal(onPath: false)
        } else if take("G") {
            try type()
            try type()
            while !take("_") { try type() }
        } else if take("T") || take("t") {
            while !take("_") {
                if atDigit { _ = try identifier() }
                try type()
            }
        } else if take("F") {
            _ = take("z")
            _ = take("Z")
            try type()
            try type()
        } else if take("R") || take("M") {
            try type()
        } else if take("P") {
            while !take("_") { try protocolName() }
        } else {
            throw fail()
        }
        depth -= 1
    }

    private mutating func protocolName() throws {
        if take("S") {
            try index()
            if peek == UInt8(ascii: "P") || peek == UInt8(ascii: "L") || atDigit { _ = try declared(onPath: false) }
        } else {
            try nominal(onPath: false)
        }
    }
}

extension SSBuilding {
    /// Whether one section holds the mapped range, outside `__TEXT` for data.
    private mutating func sectionHolds(_ address: UInt64, _ count: Int, data: Bool) throws -> Bool {
        guard image.isMapped(address, count), let segment = image.segmentIndex(address),
              !data || image.segments[segment].name != Array("__TEXT".utf8) else { return false }
        let inside = sectionsOfSegment[segment] ?? []
        try resolver.work.add(values: inside.count)
        return inside.contains {
            address >= $0.address && address - $0.address <= $0.size && UInt64(count) <= $0.size - (address - $0.address)
        }
    }

    /// §3.5, the checks at one address point.
    private mutating func runtimeName(at point: UInt64) throws -> String {
        guard case .local(let data) = try resolver.resolve(point + 32) else { throw SMDeclined("unmappedAddress") }
        let record = data & ~7
        guard record % 8 == 0 else { throw SMDeclined("misalignedAddress") }
        guard try sectionHolds(record, 72, data: true) else { throw SMDeclined("classDataNotInSection") }
        guard try image.word(record) & 1 == 0 else { throw SMDeclined("metaclassData") }
        guard case .local(let address) = try resolver.resolve(record + 24) else { throw SMDeclined("nameNotLocal") }
        let name = try resolver.string(address)
        guard !name.isEmpty else { throw SMDeclined("emptyName") }
        guard try sectionHolds(address, name.utf8.count + 1, data: false) else {
            throw SMDeclined("nameNotInSection")
        }
        return name
    }

    /// §3.5: the keys of a class.
    mutating func runtimeKeys(_ row: inout SwiftDispatchSlots.NominalType, _ index: Int) throws {
        if row.metadata.isEmpty {
            row.runtimeNameReason = row.reason
            return
        }
        var found: [[UInt8]] = []
        var name = ""
        do {
            for point in row.metadata {
                name = try runtimeName(at: point)
                if !found.contains(Array(name.utf8)) { found.append(Array(name.utf8)) }
            }
            guard found.count == 1 else { throw SMDeclined("severalNames") }
        } catch let failure as SMDeclined {
            row.runtimeNameReason = failure.reason
            return
        }
        guard nameText + name.utf8.count <= nameTextLimit else {
            row.runtimeNameReason = "nameLimit"
            return
        }
        nameText += name.utf8.count
        row.runtimeName = name
        guard name.utf8.starts(with: "_Tt".utf8) else { return }
        var parser = SSRuntimeName(name)
        do {
            try parser.parse()
            guard parser.path.joined(separator: ".").utf8.elementsEqual(metadata.types[index].name.utf8) else {
                throw SMDeclined("nameDisagrees")
            }
            if parser.own { row.privateDiscriminator = parser.discriminator }
            else { row.enclosingPrivateDiscriminator = parser.discriminator }
            row.enclosing = parser.enclosing
        } catch let failure as SMDeclined {
            row.runtimeNameDetailReason = failure.reason
        }
    }
}
