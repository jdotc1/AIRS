import Foundation

/// §2.2: what the descriptors of classes, structs and enums share.
enum SRTypeLayout {
    /// What a type descriptor, read before, leads to at run time (§2.10 to §2.12).
    static func reachInitialization(_ reading: SRReading, _ r: SRRecord) throws {
        func target(_ offset: Int) -> SRAddress? { r.rows[offset]?.facts.address }
        let flags = try reading.word(r.address)
        let traits = flags >> 16, kind = flags & 0x1f
        let size = kind == 16 ? 44 : 28
        if flags & 0x80 != 0 {  // §2.3: the cache, then the default pattern
            if let pattern = target(size + 4) {
                try reading.reach(pattern, kind == 16 ? .genericClassPattern : .genericValuePattern)
            }
            return
        }
        let metadata: SRKind? = kind == 17 ? .structMetadata : kind == 18 ? .enumMetadata : nil
        if let metadata {
            for point in reading.metadata(of: r.address) where point >= 16 { try reading.reach(point - 16, metadata) }
        }
        if traits & 3 != 1 { return }
        let resilient = kind == 16 && traits & 0x2000 != 0
        let at = size + (resilient ? 4 : 0)
        let cache = target(at), second = target(at + 4)
        if let cache { try reading.reach(cache, .metadataCache) }
        if let second {
            if resilient {
                try reading.reach(second, .resilientClassPattern)
            } else if let metadata, second >= 16 {  // no record starts below 0
                try reading.reach(second - 16, metadata)
            }
        }
    }

    static func read(_ reading: SRReading, _ r: SRRecord, isClass: Bool) throws {
        let size = isClass ? 44 : 28
        try reading.require(r.address, size)
        func word(_ offset: Int) throws -> UInt32 { try reading.word(r.address + SRAddress(offset)) }
        func require(_ offset: Int, _ count: Int) throws { try reading.require(r.address + SRAddress(offset), count) }
        let flags = try word(0)
        let traits = flags >> 16
        let generic = flags & 0x80 != 0, inverted = flags & 0x20 != 0
        let resilient = isClass && traits & 0x2000 != 0
        try reading.value(r, 0)
        try reading.context(r, 4)
        try reading.string(r, 8, traits & 4 != 0 ? .importedName : .cString)
        try reading.relative(r, 12, nullable: true)
        try reading.string(r, 16, .fieldDescriptor, nullable: true)
        if isClass {
            try reading.name(r, 20, nullable: true)
            if resilient { try reading.relative(r, 24) } else { try reading.value(r, 24) }
            for at in stride(from: 28, to: 44, by: 4) { try reading.value(r, at) }
        } else {
            try reading.value(r, 20)
            try reading.value(r, 24)
        }
        let initialization = traits & 3
        let known: UInt32 = isClass ? 0xffdf : 0x001f
        if traits & ~known != 0 || flags & 0xff00 != 0 || initialization == 3 || (inverted && isClass) {
            r.noEnd("unrecognizedFlags")
            return
        }
        var at = size
        if generic {
            guard let end = try SRGenerics.context(reading, r, at, ofType: true) else { return }
            at = end
        }
        if resilient {
            let slot = traits >> 9 & 7 == 1 || traits >> 9 & 7 == 3
            try reading.relative(r, at, slot: { _ in slot }, nullable: true)
            at += 4
        }
        if initialization == 2 {
            try reading.relative(r, at, nullable: true)
            at += 4
        } else if initialization == 1 {
            try reading.relative(r, at)
            try reading.relative(r, at + 4)
            try reading.relative(r, at + 8, nullable: true)
            at += 12
        }
        if isClass && traits & 0x8000 != 0 {
            try reading.value(r, at)
            let count = Int(try word(at + 4))
            try reading.value(r, at + 4)
            at += 8
            try require(at, 8 * count)
            for _ in 0..<count {
                try Task.checkCancellation()
                let method = try reading.word(r.address + SRAddress(at))
                try reading.value(r, at)
                try reading.reachPointer(try reading.relative(r, at + 4, nullable: true), method, SRGenerics.method)
                at += 8
            }
        }
        /// A count, then two references that may go through a slot and an implementation. `flagsAt` is the
        /// reference whose descriptor says whether the implementation is asynchronous.
        func overrides(flagsAt: Int) throws {
            let count = Int(try word(at))
            try reading.value(r, at)
            at += 4
            try require(at, 12 * count)
            for _ in 0..<count {
                try Task.checkCancellation()
                try reading.indirectable(r, at, nullable: true)
                try reading.indirectable(r, at + 4, nullable: true)
                let implementation = try reading.relative(r, at + 8, nullable: true)
                try reading.reachPointer(implementation, reading.flags(r, at + flagsAt), SRGenerics.method)
                at += 12
            }
        }
        if isClass && traits & 0x4000 != 0 { try overrides(flagsAt: 4) }
        if resilient {
            if try word(28) & 1 != 0 {
                try reading.relative(r, at)
                at += 4
            }
        }
        if traits & 8 != 0 && generic {
            r.noEnd("prespecialized")
            return
        }
        if inverted {
            try require(at, 2)
            try reading.value(r, at, 2)
            at += 2
        }
        if traits & 8 != 0 {
            at = try reading.pad(r, at)
            try reading.relative(r, at)
            at += 4
        }
        if isClass && traits & 0x40 != 0 {
            at = try reading.pad(r, at)
            try overrides(flagsAt: 0)
        }
    }
}
