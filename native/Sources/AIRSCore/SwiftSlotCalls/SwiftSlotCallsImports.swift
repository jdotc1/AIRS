/// §5.3, imported metadata and box destroyers: what the name of an imported symbol states, and the metadata
/// words of the contexts that a box destroyer is given.

/// The fixed symbols of the image whose names state metadata.
struct SCMetadataImports {
    /// Every symbol that no slot binds which can be written after the image is loaded.
    var fixed = Set<SMBytes>()
    var addressPoints = Set<SMBytes>()
    /// Those that name the start of a full record: the type stands 8 bytes behind it.
    var fullRecords = Set<SMBytes>()

    private static let named: Set<String> = ["$sSJN", "$sSSN", "$sSWN", "$sSbN", "$sSdN", "$sSfN", "$sSiN",
                                             "$sSsN", "$sSuN", "$sSvN", "$sSwN"]
    private static let fullNamed: Set<String> = ["$sytN", "$sypN", "$syXlN"]

    init() {}

    /// `bound` holds every pointer slot that binds a symbol.
    init(_ image: SMImage, _ bound: [UInt64: String], _ work: inout SMWork) throws {
        let writable = SDPlaces.writableSegments(image)
        let got = [Array("__got".utf8), Array("__auth_got".utf8)]
        let constant = image.sections.filter { got.contains($0.name) }
        var open = Set<SMBytes>()
        for (slot, name) in bound {
            try work.add(values: 1 + constant.count)
            if constant.contains(where: { slot >= $0.address && slot - $0.address < $0.size }) { continue }
            if image.segmentIndex(slot).map({ writable[$0] }) != false { open.insert(SMBytes(name)) }
        }
        for key in Set(bound.values.map { SMBytes($0) }) where !open.contains(key) {
            let name = key.string
            try work.add(values: 1 + name.utf8.count)
            fixed.insert(SMBytes(name))
            if Self.isFullRecord(name) {
                fullRecords.insert(SMBytes(name))
            } else if Self.isAddressPoint(name) {
                addressPoints.insert(SMBytes(name))
            }
        }
    }

    private static func isPlain(_ name: String) -> Bool {
        name.utf8.dropFirst(2).allSatisfy { byte in
            (0x30...0x39).contains(byte) || (0x41...0x5a).contains(byte) || (0x61...0x7a).contains(byte)
                || byte == 0x5f
        }
    }

    private static func isFullRecord(_ name: String) -> Bool {
        fullNamed.contains(name) || SMBytes.begins(name, "$sB") && SMBytes.ends(name, "N") && isPlain(name)
    }

    private static func isAddressPoint(_ name: String) -> Bool {
        if named.contains(name) { return true }
        guard SMBytes.begins(name, "$s"), !SMBytes.begins(name, "$sB"), name.utf8.count >= 4, isPlain(name) else { return false }
        return SMBytes.ends(name, "VN") || SMBytes.ends(name, "ON") || SMBytes.ends(name, "CN")
    }
}

/// A box record: the destroyer, the capture descriptor, and where the captured words stand in the object.
struct SCBoxRecord {
    let destroyer: UInt64
    let descriptor: UInt64
    let offset: Int64
    /// The address of the slot of the destroyer.
    let slot: UInt64
}

extension SCBuilding {
    /// The box records, from the rebasing pointer slots that lead to a proven capture descriptor.
    mutating func boxRecords(_ pointers: [(slot: UInt64, target: UInt64)], _ slots: Set<UInt64>,
                             _ program: SDProgram) throws -> [SCBoxRecord] {
        var targets: [UInt64: UInt64] = [:]
        for pointer in pointers { targets[pointer.slot] = pointer.target }
        var found: [SCBoxRecord] = []
        for pointer in pointers where captureDescriptors.contains(pointer.target) {
            try resolver.work.add(values: 1)
            guard pointer.slot >= 32 else { continue }
            let p = pointer.slot - 16
            guard p % 8 == 0, image.isMapped(p, 12), !slots.contains(p), try image.quad(p) == 0x400,
                  let destroyer = targets[p - 16], let index = program.function(at: destroyer),
                  program.starts[index] == destroyer else { continue }
            let offset = try image.word(p + 8)
            guard offset >= 16, offset % 8 == 0 else { continue }
            found.append(SCBoxRecord(destroyer: destroyer, descriptor: pointer.target, offset: Int64(offset),
                                     slot: p - 16))
        }
        return found
    }

    /// The bindings whose metadata the context of this capture descriptor holds, by their numbers: the word of
    /// binding `i` stands `8 i` behind the first capture. Empty when a type name cannot be read to its end.
    mutating func metadataBindings(_ descriptor: UInt64) throws -> [Int64] {
        guard image.isMapped(descriptor, 12) else { return [] }
        let captures = UInt64(try image.word(descriptor)), sources = UInt64(try image.word(descriptor + 4))
        let bindings = Int64(try image.word(descriptor + 8))
        var found: [Int64] = []
        for index in 0..<sources {
            try resolver.work.add(values: 4)
            let field = descriptor &+ 12 &+ 4 &* captures &+ 8 &* index
            guard let type = relative(field), let pack = try namesPack(type) else { return [] }
            guard !pack, let source = relative(field &+ 4), let number = try bindingNumber(source),
                  number < bindings else { continue }
            found.append(number)
        }
        return found
    }

    private func relative(_ field: UInt64) -> UInt64? {
        guard let word = try? image.word(field), word != 0 else { return nil }
        return field &+ UInt64(bitPattern: Int64(Int32(bitPattern: word)))
    }

    /// Whether the type name ends in `QP`, a symbolic reference being no character; nil when it cannot be read
    /// to its closing zero.
    private mutating func namesPack(_ address: UInt64) throws -> Bool? {
        var at = address
        var last: (UInt8, UInt8) = (0, 0)
        while image.isMapped(at, 1) {
            try resolver.work.add(1)
            let byte = try image.byte(at)
            var size: UInt64 = 1
            switch byte {
            case 0: return last.0 == UInt8(ascii: "Q") && last.1 == UInt8(ascii: "P")
            case 0x01...0x17: size = 5
            case 0x18...0x1f: size = 9
            default: last = (last.1, byte)
            }
            guard image.isMapped(at, Int(size)), at <= .max - size else { return nil }
            at += size
        }
        return nil
    }

    /// `i` of a source string that is exactly `B` and the decimal number `i` without a leading zero.
    private mutating func bindingNumber(_ address: UInt64) throws -> Int64? {
        guard image.isMapped(address, 1), try image.byte(address) == UInt8(ascii: "B") else { return nil }
        var at = address &+ 1
        var number: Int64 = 0
        var digits = 0
        while image.isMapped(at, 1) {
            try resolver.work.add(1)
            let byte = try image.byte(at)
            if byte == 0 { return digits > 0 ? number : nil }
            guard (0x30...0x39).contains(byte), !(digits == 1 && number == 0), digits < 10 else { return nil }
            number = number * 10 + Int64(byte - 0x30)
            digits += 1
            at &+= 1
        }
        return nil
    }
}
