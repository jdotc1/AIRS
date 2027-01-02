/// §3. The export trie can establish an exact descriptor name without a symbol table.
/// The iterative traversal has separate bounds for input, nodes and accumulated name bytes.
enum SWExports {
    static func read(_ image: SMImage) -> [UInt64: String] {
        var command: Range<Int>?
        var at = 32
        // M checked the load command envelope. Check the specific export fields here.
        for _ in 0..<Int(image.u32(file: 16)) {
            let kind = image.u32(file: at), size = Int(image.u32(file: at + 4))
            if kind == 0x8000_0033 || kind == 0x22 || kind == 0x8000_0022 {
                let field = kind == 0x8000_0033 ? 8 : 40
                guard command == nil, size >= field + 8 else { return [:] }
                let offset = Int(image.u32(file: at + field))
                let count = Int(image.u32(file: at + field + 4))
                guard count > 0, count <= 8_388_608, offset + count <= image.bytes.count else { return [:] }
                command = offset..<(offset + count)
            }
            at += size
        }
        guard let command else { return [:] }
        return (try? trie(Array(image.bytes[command]), base: image.imageBase)) ?? [:]
    }

    enum Invalid: Error { case trie }

    static func trie(_ bytes: [UInt8], base: UInt64) throws -> [UInt64: String] {
        func number(_ position: inout Int, _ end: Int) throws -> UInt64 {
            var value: UInt64 = 0
            for i in 0..<10 {
                guard position < end else { throw Invalid.trie }
                let byte = bytes[position]
                position += 1
                guard i < 9 || byte <= 1 else { throw Invalid.trie }
                value |= UInt64(byte & 127) << (7 * i)
                if byte < 128 { return value }
            }
            throw Invalid.trie
        }

        guard !bytes.isEmpty else { throw Invalid.trie }
        var pending: [(Int, [UInt8])] = [(0, [])]
        var offsets: Set<Int> = [0]
        var used = [Bool](repeating: false, count: bytes.count)
        var names: [UInt64: [UInt8]] = [:]
        var ambiguous: Set<UInt64> = []
        var occurrences: [[UInt8]: Int] = [:]
        var text = 0
        while let (start, prefix) = pending.popLast() {
            guard !used[start] else { throw Invalid.trie }
            var at = start
            let size = try number(&at, bytes.count)
            guard size < UInt64(bytes.count - at) else { throw Invalid.trie }
            let end = at + Int(size)
            if size > 0 {
                let flags = try number(&at, end), value = try number(&at, end)
                switch flags {
                case 0, 4:
                    let (address, overflow) = base.addingReportingOverflow(value)
                    guard !overflow else { throw Invalid.trie }
                    occurrences[prefix, default: 0] += 1
                    if names.updateValue(prefix, forKey: address) != nil { ambiguous.insert(address) }
                case 8, 12:
                    guard let stop = bytes[at..<min(end, at + 1025)].firstIndex(of: 0) else { throw Invalid.trie }
                    at = stop + 1
                case 16, 20: _ = try number(&at, end)
                case 1, 2, 5, 6: break
                default: throw Invalid.trie
                }
                guard at == end else { throw Invalid.trie }
            }
            at = end + 1
            for _ in 0..<Int(bytes[end]) {
                let limit = min(bytes.count, at + 1025 - prefix.count)
                guard let stop = bytes[at..<limit].firstIndex(of: 0), stop > at else { throw Invalid.trie }
                let first = at
                text += prefix.count + stop - first
                at = stop + 1
                let offset = try number(&at, bytes.count)
                guard offset < UInt64(bytes.count), offsets.count < 65_536, text <= 16_777_216,
                      offsets.insert(Int(offset)).inserted else { throw Invalid.trie }
                pending.append((Int(offset), prefix + bytes[first..<stop]))
            }
            for index in start..<at {
                guard !used[index] else { throw Invalid.trie }
                used[index] = true
            }
        }
        var result: [UInt64: String] = [:]
        for (address, bytes) in names where !ambiguous.contains(address) && occurrences[bytes] == 1 {
            if bytes.starts(with: "_$s".utf8), bytes.allSatisfy({ $0 < 128 }) {
                result[address] = String(decoding: bytes.dropFirst(), as: UTF8.self)
            }
        }
        return result
    }

    private static func identifier(_ bytes: [UInt8], _ position: inout Int) -> String? {
        let start = position
        guard start < bytes.count, bytes[start] != 48 else { return nil }
        var length = 0
        while position < bytes.count, (48...57).contains(bytes[position]) {
            guard position - start < 4 else { return nil }
            length = length * 10 + Int(bytes[position] - 48)
            position += 1
        }
        let first = position
        guard length > 0, first + length <= bytes.count else { return nil }
        while position < first + length {
            let byte = bytes[position]
            guard (65...90).contains(byte) || (97...122).contains(byte) || byte == 95 ||
                    (position > first && (48...57).contains(byte)) else { return nil }
            position += 1
        }
        return String(decoding: bytes[first..<position], as: UTF8.self)
    }

    static func protocolName(_ symbol: String?, member: Bool = false) -> String? {
        guard let symbol, symbol.utf8.count <= 1024 else { return nil }
        let proto = Array(symbol.utf8)
        var first = 2
        guard proto.starts(with: "$s".utf8),
              let module = identifier(proto, &first), let type = identifier(proto, &first) else { return nil }
        if member {
            guard proto[first...].first == 80, proto.suffix(2).elementsEqual("Tq".utf8) else { return nil }
        } else if !proto[first...].elementsEqual("Mp".utf8) { return nil }
        return module + "." + type
    }

    static func declaration(owner: String?, requirement: String?) -> SWDeclaration? {
        guard let owner, let requirement, protocolName(owner) != nil, requirement.utf8.count <= 1024 else { return nil }
        let proto = Array(owner.utf8), member = Array(requirement.utf8)
        guard member.starts(with: proto.dropLast(2) + [80]) else { return nil }
        var position = proto.count - 1
        guard identifier(member, &position) != nil,
              member[position...].allSatisfy({ $0 < 128 }) else { return nil }
        let tail = String(decoding: member[position...], as: UTF8.self)
        guard tail.hasSuffix("Tq") else { return nil }
        let suffix = String(tail.dropLast(2))
        func make(_ kind: String, _ parameters: [String], _ result: String, _ effects: String = "sync") -> SWDeclaration {
            let receiver = suffix == "SivgZ" ? "metatype" : "instance"
            return .init(kind: kind, signature: .init(receiver: receiver, parameters: parameters,
                                                       result: result, effects: effects))
        }
        switch suffix {
        case "Sivg", "SivgZ": return make("getter", [], "Int")
        case "Sivs": return make("setter", ["Int"], "Void")
        case "SivM": return make("modifyCoroutine", [], "Void")
        default: break
        }
        for (ending, effects) in [("YaKF", "asyncThrows"), ("YaF", "async"), ("KF", "throws"), ("F", "sync")] {
            guard suffix.hasSuffix(ending) else { continue }
            switch suffix.dropLast(ending.count) {
            case "Siy": return make("method", [], "Int", effects)
            case "yS2i": return make("method", ["Int"], "Int", effects)
            case "yySi": return make("method", ["Int"], "Void", effects)
            default: return nil
            }
        }
        return nil
    }
}
