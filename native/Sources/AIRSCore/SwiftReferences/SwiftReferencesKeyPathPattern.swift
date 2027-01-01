import Foundation

extension SRKind {
    /// §2.18.
    static let keyPathPattern = SRKind(name: "keyPathPattern", read: { try SRKeyPath.pattern($0, $1) })
}

/// The pattern and its components.
private enum SRKeyPath {
    /// Where the component behind one starts, and whether that one was an external property.
    struct Step {
        let next: Int
        var external = false
    }

    /// A reference to a mangled name whose bit 0 is set.
    static func taggedName(_ reading: SRReading, _ r: SRRecord, _ at: Int) throws {
        if try reading.signed(r.address + SRAddress(at)) & 1 == 0 {
            try reading.notRead(r, at, 4)
            return
        }
        try reading.name(r, at, mask: 1)
    }

    static func pattern(_ reading: SRReading, _ r: SRRecord) throws {
        r.alignment = 8
        try reading.require(r.address, 24)
        let header = try reading.word(r.address + 20)
        let size = Int(header & 0xff_ffff)
        try reading.relative(r, 0, nullable: true)
        if let environment = try reading.relative(r, 4, nullable: true) {
            try reading.reach(environment, .genericEnvironment)
        }
        try taggedName(reading, r, 8)
        try taggedName(reading, r, 12)
        try reading.string(r, 16, nullable: true)
        try reading.value(r, 20)
        if header & 0x7f00_0000 != 0 || size % 4 != 0 {
            r.noEnd("patternHeader")
            return
        }
        try reading.require(r.address + 24, size)
        var at = 24, external = false
        let end = 24 + size
        while at < end {
            try Task.checkCancellation()
            guard let step = try component(reading, r, at, end, afterExternal: external) else { return }
            (at, external) = (step.next, step.external)
            if external || at >= end { continue }
            try taggedName(reading, r, at)
            at += 4
            if at >= end { r.reasons.insert("patternComponents") }  // a name with no component behind it
        }
    }

    /// One component from `at`, or nil when the rest of the pattern, whose end the header states, cannot be read.
    static func component(_ reading: SRReading, _ r: SRRecord, _ at: Int, _ end: Int,
                          afterExternal: Bool) throws -> Step? {
        let header = try reading.word(r.address + SRAddress(at))
        let kind = header >> 24, payload = header & 0xff_ffff

        func rest() throws -> Step? {
            try reading.notRead(r, at, end - at)
            return nil
        }

        if afterExternal && kind != 1 && kind != 2 && kind != 3 { return try rest() }
        switch kind {
        case 1, 3:  // a stored property of a struct or a class
            let offset = payload & 0x7f_ffff
            let length = offset >= 0x7f_fffd ? 8 : 4
            if at + length > end { return try rest() }
            try reading.value(r, at)
            if offset == 0x7f_fffd {
                try reading.indirectable(r, at + 4)
            } else if offset >= 0x7f_fffd {
                try reading.value(r, at + 4)
            }
            return Step(next: at + length)
        case 4:  // optional chaining, wrapping or forcing
            if payload > 2 { return try rest() }
            try reading.value(r, at)
            return Step(next: at + 4)
        case 2:  // computed
            let how = payload & 15, numeric = payload & 0x30_0000
            let setter = payload & 0x40_0000 != 0, arguments = payload & 0x8_0000 != 0
            if payload & 0x07_fff0 != 0 || how > 2 || numeric == 0x30_0000 || (numeric != 0 && how != 0) {
                return try rest()
            }
            let length = 4 * (3 + (setter ? 1 : 0) + (arguments ? 3 : 0))
            if at + length > end { return try rest() }
            try reading.value(r, at)
            if numeric != 0 {
                try reading.value(r, at + 4)
            } else {
                try reading.relative(r, at + 4, slot: { _ in how == 2 })
            }
            try reading.relative(r, at + 8)
            var next = at + 12
            if setter {
                try reading.relative(r, next)
                next += 4
            }
            if arguments {
                try reading.relative(r, next)
                if let table = try reading.relative(r, next + 4, nullable: true) {
                    try reading.reach(table, .keyPathArgumentWitnesses)
                }
                try reading.relative(r, next + 8)
                next += 12
            }
            return Step(next: next)
        case 0:  // an external property: its descriptor and arguments, then a component
            let count = Int(payload)
            let length = 8 + 4 * count
            if at + length >= end { return try rest() }
            try reading.value(r, at)
            if try reading.word(r.address + SRAddress(at + 4)) != 0 {
                try reading.indirectable(r, at + 4)
            } else {
                try reading.value(r, at + 4)
            }
            for index in 0..<count {
                try Task.checkCancellation()
                try taggedName(reading, r, at + 8 + 4 * index)
            }
            return Step(next: at + length, external: true)
        default:
            return try rest()
        }
    }
}
