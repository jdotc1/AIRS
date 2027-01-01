import Foundation

/// §2.14: the Objective-C data of a class.
enum SRObjCLayout {
    private static let stringSections = ["__cstring", "__objc_methname", "__objc_classname", "__objc_methtype",
                                         "__swift5_reflstr"]

    /// A word of 8 bytes that is a reference when the linker states a fixup, else a value. The target.
    @discardableResult
    static func wordSlot(_ reading: SRReading, _ r: SRRecord, _ offset: Int, mask: UInt64 = 0,
                         filled: Bool = false) throws -> SRAddress? {
        let address = r.address + SRAddress(offset)
        if reading.slot(address) != nil { return try reading.pointer(r, offset, mask: mask) }
        if reading.isFixed(address) {
            try reading.notRead(r, offset, 8)
        } else {
            try reading.value(r, offset, 8, runtime: filled)
        }
        return nil
    }

    /// A record of the Objective-C data of a class, where 8 bytes are mapped and aligned.
    @discardableResult
    static func dataRecord(_ reading: SRReading, _ address: SRAddress, _ kind: SRKind) throws -> SRRecord? {
        let isMethods = kind.name == "objcMethodList"
        if address % (isMethods ? 4 : 8) != 0 || (try? reading.require(address, 8)) == nil { return nil }
        // A list that holds pointers needs fixups, so it is not in __TEXT; a list of relative methods can be.
        if !isMethods && (reading.section(address) ?? "__TEXT,").utf8.starts(with: "__TEXT,".utf8) { return nil }
        return try reading.reach(address, kind)
    }

    /// `class_ro_t` of a class or a metaclass. What it relies on is set where it is reached, so that it does not
    /// depend on which record is read first.
    static func reachClassData(_ reading: SRReading, _ address: SRAddress, foreign: Bool, swift: Bool,
                               filled: Bool) throws {
        guard let record = try dataRecord(reading, address, .classData) else { return }
        if swift { record.ofSwift = true }
        if filled { record.objcFills = true }
        if foreign { record.relies.insert("superclassOfOtherImage") }
    }

    /// A C string that the Objective-C data leads to. An empty one outside the sections of strings is a zero byte
    /// that the linker found elsewhere: a target, no record.
    static func text(_ reading: SRReading, _ address: SRAddress) throws {
        if (try? reading.require(address, 1)) == nil { return }
        let parts = (reading.section(address) ?? ",").utf8.split(separator: UInt8(ascii: ","),
                                                                 omittingEmptySubsequences: false)
        let section = parts.count > 1 ? parts.dropFirst().first : nil
        if try reading.byte(address) != 0
            || stringSections.contains(where: { name in section.map { $0.elementsEqual(name.utf8) } ?? false }) {
            try reading.reach(address, .cString)
        }
    }

    /// A pointer to a C string, or null.
    static func textPointer(_ reading: SRReading, _ r: SRRecord, _ offset: Int) throws {
        if let target = try wordSlot(reading, r, offset) { try text(reading, target) }
    }

    /// A pointer to a list, or null. The low bit marks a list of lists, which is not read.
    @discardableResult
    private static func list(_ reading: SRReading, _ r: SRRecord, _ offset: Int, _ kind: SRKind) throws -> SRRecord? {
        guard let target = try wordSlot(reading, r, offset) else { return nil }
        return try dataRecord(reading, target, kind)
    }

    /// What the `class_ro_t` at `at` of the extra data `r` leads to. Its bytes are claimed by `r`.
    static func lists(_ reading: SRReading, _ r: SRRecord, _ at: Int) throws {
        func target(_ offset: Int) -> SRAddress? { r.rows[at + offset]?.facts.address }
        for offset in [16, 24, 56] {
            if let target = target(offset) { try text(reading, target) }
        }
        let lists: [(Int, SRKind)] = [(32, .objcMethodList), (40, .objcProtocolList), (48, .objcIvarList),
                                      (64, .objcPropertyList)]
        for (offset, kind) in lists {
            if let target = target(offset) { try dataRecord(reading, target, kind)?.ofSwift = true }
        }
    }

    static func classData(_ reading: SRReading, _ r: SRRecord) throws {
        r.alignment = 8
        try reading.require(r.address, 72)
        let flags = try reading.word(r.address)
        for offset in [0, 4, 8, 12] {  // flags, instance start and size, reserved
            try reading.value(r, offset, 4, runtime: (offset == 4 || offset == 8) && r.objcFills)
        }
        try textPointer(reading, r, 16)  // ivar layout: bytes up to a zero byte
        try textPointer(reading, r, 24)  // name
        try list(reading, r, 32, .objcMethodList)
        try list(reading, r, 40, .objcProtocolList)
        if let ivars = try list(reading, r, 48, .objcIvarList) {
            ivars.ofSwift = r.ofSwift
            ivars.objcFills = r.objcFills
        }
        try textPointer(reading, r, 56)  // weak ivar layout
        try list(reading, r, 64, .objcPropertyList)
        if flags & ~0x7ff != 0 {
            r.noEnd("unrecognizedFlags")
        } else if flags & 0x40 != 0 {  // a Swift metadata initializer behind the properties
            try wordSlot(reading, r, 72)
        }
    }

    /// The header of a list with an entry size and a count.
    static func entries(_ reading: SRReading, _ r: SRRecord, mask: UInt32,
                        size: (UInt32) -> Int?) throws -> (flags: UInt32, offsets: StrideTo<Int>)? {
        let word = try reading.word(r.address), count = Int(try reading.word(r.address + 4))
        r.alignment = word & mask & 0x8000_0000 != 0 ? 4 : 8
        if r.address % SRAddress(r.alignment) != 0 {
            r.noEnd("misaligned")
            return nil
        }
        try reading.value(r, 0)
        try reading.value(r, 4)
        let flags = word & mask, each = Int(word & ~mask)
        if size(flags) != each {
            r.noEnd("entrySize")
            return nil
        }
        try reading.require(r.address + 8, each * count)
        return (flags, stride(from: 8, to: 8 + each * count, by: each))
    }

    /// Of the flags, bit 31 says that the entries are three relative references. The others are not written by a
    /// linker and are not read.
    static func methods(_ reading: SRReading, _ r: SRRecord) throws {
        guard let found = try entries(reading, r, mask: 0xffff_0003,
                                      size: { $0 == 0x8000_0000 ? 12 : $0 == 0 ? 24 : nil }) else { return }
        for at in found.offsets {
            try Task.checkCancellation()
            if found.flags == 0 {
                try textPointer(reading, r, at)
                try textPointer(reading, r, at + 8)
                try wordSlot(reading, r, at + 16)
                continue
            }
            try reading.relative(r, at, slot: { _ in true })  // the selector reference
            if let selector = r.rows[at]?.facts.address { try text(reading, selector) }
            if let types = try reading.relative(r, at + 4, nullable: true) { try text(reading, types) }
            try reading.relative(r, at + 8, nullable: true)
        }
    }

    static func ivars(_ reading: SRReading, _ r: SRRecord) throws {
        guard let found = try entries(reading, r, mask: 0, size: { _ in 32 }) else { return }
        for at in found.offsets {
            try Task.checkCancellation()
            // The ivar offset variable, or null.
            if let variable = try wordSlot(reading, r, at), variable % 4 == 0,
               (try? reading.require(variable, 4)) != nil {
                let offset = try reading.reach(variable, .objcIvarOffset)
                offset.widths.insert(r.ofSwift ? 8 : 4)
                if r.objcFills { offset.objcFills = true }
            }
            try textPointer(reading, r, at + 8)
            try textPointer(reading, r, at + 16)
            try reading.value(r, at + 24)
            try reading.value(r, at + 28)
        }
    }

    /// The variable that `ivar_t` points to. Of a class with the Swift bit it is 8 bytes.
    static func ivarOffset(_ reading: SRReading, _ r: SRRecord) throws {
        if r.widths.count > 1 {
            r.reasons.insert("twoLengths")
        } else if r.widths.isEmpty {
            r.noEnd("ivarOffsetWidth")  // no ivar list says whose it is
        }
        let width = r.widths.max() ?? 4
        r.alignment = width == 8 && r.address % 8 == 0 ? 8 : 4
        try reading.require(r.address, width)
        try reading.value(r, 0, 4, runtime: r.objcFills)
        if width == 8 {
            try reading.value(r, 4)
            if r.address % 8 != 0 { r.reasons.insert("misaligned") }
            if try reading.word(r.address + 4) != 0 { r.reasons.insert("upperHalfNotZero") }
        }
    }

    /// `protocol_t`: the fields behind the flags are there as far as its size says.
    static func protocolRecord(_ reading: SRReading, _ r: SRRecord) throws {
        r.alignment = 8
        try reading.require(r.address, 72)
        let size = Int(try reading.word(r.address + 64))
        try wordSlot(reading, r, 0)  // isa
        try textPointer(reading, r, 8)
        try list(reading, r, 16, .objcProtocolList)
        for offset in [24, 32, 40, 48] { try list(reading, r, offset, .objcMethodList) }
        try list(reading, r, 56, .objcPropertyList)
        try reading.value(r, 64)
        try reading.value(r, 68)
        if ![72, 80, 88, 96].contains(size) {
            r.noEnd("protocolSize")
            return
        }
        try reading.require(r.address, size)
        if size >= 80 { try wordSlot(reading, r, 72) }  // the extended method types
        if size >= 88 { try textPointer(reading, r, 80) }  // the demangled name
        if size >= 96 { try list(reading, r, 88, .objcPropertyList) }  // class properties
    }
}
