/// String literals (contract §5.15).
extension SMImage {
    /// The strings: the first `__cstring` of `__TEXT`, when it holds zero-terminated strings and all of it is mapped.
    var literalStrings: (range: Range<UInt64>, segment: Int)? { zeroTerminatedStrings("__cstring") }

    /// The first section of this name in `__TEXT`, under the conditions of the strings.
    func zeroTerminatedStrings(_ name: String) -> (range: Range<UInt64>, segment: Int)? {
        guard let section = textSection(name), section.flags & 0xff == 2,
              section.size <= UInt64(bytes.count), section.size <= .max - section.address,
              isMapped(section.address, Int(section.size)) else { return nil }
        return (section.address..<(section.address + section.size), section.segment)
    }
}

extension SDShapes {
    /// The literal at `address` in the strings, when its text is as every use of it says. `long` says that a
    /// use keeps it as two words. Each byte of a text that starts as one is a unit of work, and no two such
    /// texts share a byte.
    func stringLiteral(at address: UInt64, strings: Range<UInt64>, long: Bool, statements: [SDCode.Literal],
                       _ work: inout SMWork) throws -> SDCandidate? {
        guard strings.contains(address),
              address == strings.lowerBound || (try? image.byte(address - 1)) == 0 else { return nil }
        var end = address
        var ascii = true
        var text: [UInt8] = []
        while true {
            guard end < strings.upperBound, let byte = try? image.byte(end) else { return nil }
            try work.add(1)
            if byte == 0 { break }
            if byte >= 0x80 { ascii = false }
            text.append(byte)
            end += 1
        }
        guard text.count > (long ? 15 : 0), String(validating: text, as: UTF8.self) != nil else { return nil }
        for statement in statements {
            try work.add(1)
            if let count = statement.count, count != UInt64(text.count) { return nil }
            if let stated = statement.ascii, stated != ascii { return nil }
        }
        var result = SDCandidate(address: address, end: end + 1, kind: "stringLiteral")
        result.size = UInt64(text.count)
        result.ascii = ascii
        return result
    }
}
