import Foundation

/// The canonical form of §12.1: keys in byte order, no spaces, ASCII only, one final line feed.
indirect enum SMJSON: Sendable {
    case object([String: SMJSON])
    case array([SMJSON])
    /// An object with its keys once each: to be written, in any order; as parsed, ascending by UTF-8 bytes.
    case fields([(key: String, value: SMJSON)])
    /// A list whose elements are made one at a time while it is written, so that a long one is never held.
    case list(count: Int, element: @Sendable (Int) -> SMJSON)
    case string(String)
    case integer(UInt64)
    /// Below zero, by its magnitude. Documents that hold one have no decoder.
    case negative(UInt64)
    case bool(Bool)
    case null

    static func invalid() -> SwiftMetadataRefusal { .init(code: "invalidDocument") }
    static func list<Element: Sendable>(_ elements: [Element], _ make: @escaping @Sendable (Element) -> SMJSON) -> SMJSON {
        .list(count: elements.count) { make(elements[$0]) }
    }

    func write(into output: inout [UInt8]) {
        switch self {
        case .object(let values): SMJSON.fields(values.map { ($0.key, $0.value) }).write(into: &output)
        case .fields(let values):
            output.append(123)
            for (position, field) in values.sorted(by: { $0.key.utf8.lexicographicallyPrecedes($1.key.utf8) }).enumerated() {
                if position > 0 { output.append(44) }
                Self.quote(field.key, into: &output)
                output.append(58)
                field.value.write(into: &output)
            }
            output.append(125)
        case .array(let values): SMJSON.list(values) { $0 }.write(into: &output)
        case .list(let count, let element):
            output.append(91)
            for position in 0..<count {
                if position > 0 { output.append(44) }
                element(position).write(into: &output)
            }
            output.append(93)
        case .string(let value): Self.quote(value, into: &output)
        case .integer(let value): output += Array(String(value).utf8)
        case .negative(let value): output += Array(("-" + String(value)).utf8)
        case .bool(let value): output += Array((value ? "true" : "false").utf8)
        case .null: output += Array("null".utf8)
        }
    }

    private static func quote(_ value: String, into output: inout [UInt8]) {
        let hex = Array("0123456789abcdef".utf8)
        output.append(34)
        for unit in value.utf16 {
            switch unit {
            case 34, 92: output.append(92); output.append(UInt8(unit))
            case 8: output += [92, 98]
            case 9: output += [92, 116]
            case 10: output += [92, 110]
            case 12: output += [92, 102]
            case 13: output += [92, 114]
            case 0x20...0x7e: output.append(UInt8(unit))
            default:
                output += [92, 117]
                for shift in [12, 8, 4, 0] { output.append(hex[Int(unit >> shift & 15)]) }
            }
        }
        output.append(34)
    }

    /// Elements of lists and UTF-8 bytes of string values, for the document limits.
    func measure(items: inout Int, strings: inout Int) {
        switch self {
        case .object(let values): for value in values.values { value.measure(items: &items, strings: &strings) }
        case .fields(let values): for field in values { field.value.measure(items: &items, strings: &strings) }
        case .array(let values): SMJSON.list(values) { $0 }.measure(items: &items, strings: &strings)
        case .list(let count, let element):
            items += count
            for position in 0..<count { element(position).measure(items: &items, strings: &strings) }
        case .string(let value): strings += value.utf8.count
        case .integer, .negative, .bool, .null: break
        }
    }

    /// None of the keys stands anywhere in the value.
    func isFree(of keys: Set<String>) -> Bool {
        switch self {
        case .object(let values): values.allSatisfy { !keys.contains($0.key) && $0.value.isFree(of: keys) }
        case .fields(let values): values.allSatisfy { !keys.contains($0.key) && $0.value.isFree(of: keys) }
        case .array(let values): values.allSatisfy { $0.isFree(of: keys) }
        case .list(let count, let element): (0..<count).allSatisfy { element($0).isFree(of: keys) }
        case .string, .integer, .negative, .bool, .null: true
        }
    }

    /// Accepts no more than the writer produces; `decode` compares the bytes afterwards.
    struct Parser {
        let bytes: [UInt8]
        var position = 0
        var values = 0

        init(_ bytes: [UInt8]) { self.bytes = bytes }

        private var peek: UInt8? { position < bytes.count ? bytes[position] : nil }
        private mutating func take() throws -> UInt8 {
            guard let byte = peek else { throw invalid() }
            position += 1
            return byte
        }
        private mutating func expect(_ text: String) throws {
            for byte in text.utf8 where try take() != byte { throw invalid() }
        }

        mutating func value(depth: Int = 0) throws -> SMJSON {
            values += 1
            guard depth < 12, values <= 24_000_000 else { throw invalid() }
            if values & 0xfff == 0 { try Task.checkCancellation() }
            switch peek {
            case 123:
                position += 1
                var result: [(key: String, value: SMJSON)] = []
                if peek == 125 { position += 1; return .fields(result) }
                while true {
                    let key = try string()
                    // Strictly ascending bytes: the canonical order, with no key twice. Hashing or comparing a
                    // `String` goes by Unicode equivalence, which is quadratic on a long run of combining marks.
                    if let last = result.last, !last.key.utf8.lexicographicallyPrecedes(key.utf8) { throw invalid() }
                    try expect(":")
                    result.append((key, try value(depth: depth + 1)))
                    let next = try take()
                    if next == 125 { return .fields(result) }
                    guard next == 44 else { throw invalid() }
                }
            case 91:
                position += 1
                var result: [SMJSON] = []
                if peek == 93 { position += 1; return .array(result) }
                while true {
                    result.append(try value(depth: depth + 1))
                    let next = try take()
                    if next == 93 { return .array(result) }
                    guard next == 44 else { throw invalid() }
                }
            case 34: return .string(try string())
            case 116: try expect("true"); return .bool(true)
            case 102: try expect("false"); return .bool(false)
            default:
                var number: UInt64 = 0
                var digits = 0
                while let byte = peek, byte >= 48, byte <= 57 {
                    let (product, first) = number.multipliedReportingOverflow(by: 10)
                    let (sum, second) = product.addingReportingOverflow(UInt64(byte - 48))
                    guard !first, !second else { throw invalid() }
                    number = sum
                    digits += 1
                    position += 1
                }
                guard digits > 0 else { throw invalid() }
                return .integer(number)
            }
        }

        private mutating func unit() throws -> UInt16 {
            var value: UInt16 = 0
            for _ in 0..<4 {
                guard let digit = Character(UnicodeScalar(try take())).hexDigitValue else { throw invalid() }
                value = value << 4 | UInt16(digit)
            }
            return value
        }

        private mutating func string() throws -> String {
            try expect("\"")
            var units: [UInt16] = []
            while true {
                let byte = try take()
                if byte == 34 { return String(decoding: units, as: UTF16.self) }
                if byte != 92 { units.append(UInt16(byte)); continue }
                switch try take() {
                case 98: units.append(8)
                case 116: units.append(9)
                case 110: units.append(10)
                case 102: units.append(12)
                case 114: units.append(13)
                case 117: units.append(try unit())
                case let other: units.append(UInt16(other))
                }
            }
        }
    }
}

/// Builds an object, leaving out what §12.1 leaves out: absent, false and empty values.
struct SMBuilder {
    private var values: [(key: String, value: SMJSON)] = []
    var json: SMJSON { .fields(values) }

    mutating func put(_ key: String, _ value: SMJSON) { values.append((key, value)) }
    mutating func text(_ key: String, _ value: String?) { if let value, !value.isEmpty { put(key, .string(value)) } }
    mutating func number(_ key: String, _ value: Int?) { if let value { put(key, .integer(UInt64(max(0, value)))) } }
    mutating func flag(_ key: String, _ value: Bool) { if value { put(key, .bool(true)) } }
    mutating func address(_ key: String, _ value: UInt64?) { if let value { put(key, .string("0x" + String(value, radix: 16))) } }
    mutating func list<Element: Sendable>(_ key: String, _ value: [Element], _ make: @escaping @Sendable (Element) -> SMJSON) {
        if !value.isEmpty { put(key, .list(value, make)) }
    }
    mutating func strings(_ key: String, _ value: [String]) { list(key, value) { .string($0) } }
    mutating func counts(_ key: String, _ value: [String: Int]) {
        if !value.isEmpty { put(key, .object(value.mapValues { .integer(UInt64(max(0, $0))) })) }
    }
}

/// A parsed object, read by key. A missing required key or a wrong type refuses the document.
struct SMObject {
    private let fields: [(key: String, value: SMJSON)]
    /// Only for a parsed value: the lookup needs its keys ascending by bytes.
    init(_ json: SMJSON) throws {
        guard case .fields(let fields) = json else { throw SMJSON.invalid() }
        self.fields = fields
    }

    subscript(key: String) -> SMJSON? {
        var low = 0, high = fields.count
        while low < high {
            let middle = (low + high) / 2
            if fields[middle].key.utf8.lexicographicallyPrecedes(key.utf8) { low = middle + 1 } else { high = middle }
        }
        return low < fields.count && fields[low].key.utf8.elementsEqual(key.utf8) ? fields[low].value : nil
    }

    func holds(_ key: String, _ text: String) -> Bool {
        guard case .string(let value)? = self[key] else { return false }
        return value.utf8.elementsEqual(text.utf8)
    }

    /// A name or a text from the image: compare and hash it by its bytes alone.
    func text(_ key: String) throws -> String? {
        guard let value = self[key] else { return nil }
        guard case .string(let text) = value else { throw SMJSON.invalid() }
        return text
    }
    func requiredText(_ key: String) throws -> String {
        guard let value = try text(key) else { throw SMJSON.invalid() }
        return value
    }
    /// A string whose values M fixes: ASCII, checked before anything hashes or compares it.
    private static func term(_ text: String) throws -> String {
        guard text.utf8.allSatisfy({ $0 < 0x80 }) else { throw SMJSON.invalid() }
        return text
    }
    func term(_ key: String) throws -> String? { try text(key).map(Self.term) }
    func requiredTerm(_ key: String) throws -> String {
        guard let value = try term(key) else { throw SMJSON.invalid() }
        return value
    }
    func terms(_ key: String) throws -> [String] { try strings(key).map(Self.term) }
    func number(_ key: String) throws -> Int? {
        guard let value = self[key] else { return nil }
        guard case .integer(let number) = value, let result = Int(exactly: number) else { throw SMJSON.invalid() }
        return result
    }
    func requiredNumber(_ key: String) throws -> Int {
        guard let value = try number(key) else { throw SMJSON.invalid() }
        return value
    }
    /// A number that may not fit `Int`.
    func unsigned(_ key: String) throws -> UInt64? {
        guard let value = self[key] else { return nil }
        guard case .integer(let number) = value else { throw SMJSON.invalid() }
        return number
    }
    func word(_ key: String) throws -> UInt32? {
        guard let value = try number(key) else { return nil }
        guard let result = UInt32(exactly: value) else { throw SMJSON.invalid() }
        return result
    }
    func requiredWord(_ key: String) throws -> UInt32 {
        guard let value = try word(key) else { throw SMJSON.invalid() }
        return value
    }
    func flag(_ key: String) throws -> Bool {
        guard let value = self[key] else { return false }
        guard case .bool(let flag) = value else { throw SMJSON.invalid() }
        return flag
    }
    func address(_ key: String) throws -> UInt64? {
        guard let value = try term(key) else { return nil }
        guard value.hasPrefix("0x"), let result = UInt64(value.dropFirst(2), radix: 16) else { throw SMJSON.invalid() }
        return result
    }
    func requiredAddress(_ key: String) throws -> UInt64 {
        guard let value = try address(key) else { throw SMJSON.invalid() }
        return value
    }
    func list<T>(_ key: String, _ make: (SMJSON) throws -> T) throws -> [T] {
        guard let value = self[key] else { return [] }
        guard case .array(let items) = value else { throw SMJSON.invalid() }
        return try items.map(make)
    }
    func object<T>(_ key: String, _ make: (SMObject) throws -> T) throws -> T? {
        guard let value = self[key] else { return nil }
        return try make(SMObject(value))
    }
    func required<T>(_ key: String, _ make: (SMObject) throws -> T) throws -> T {
        guard let value = try object(key, make) else { throw SMJSON.invalid() }
        return value
    }
    func strings(_ key: String) throws -> [String] {
        try list(key) { guard case .string(let text) = $0 else { throw SMJSON.invalid() }; return text }
    }
    /// Lists of addresses by reason, each list not empty and strictly ascending.
    func addresses(_ key: String) throws -> [String: [UInt64]] {
        guard let value = self[key] else { return [:] }
        guard case .fields(let entries) = value else { throw SMJSON.invalid() }
        var result = [String: [UInt64]](minimumCapacity: entries.count)
        for entry in entries {
            guard case .array(let items) = entry.value, !items.isEmpty else { throw SMJSON.invalid() }
            let found = try items.map { item -> UInt64 in
                guard case .string(let text) = item, text.hasPrefix("0x"), text.utf8.count <= 18,
                      let address = UInt64(text.dropFirst(2), radix: 16) else { throw SMJSON.invalid() }
                return address
            }
            guard zip(found, found.dropFirst()).allSatisfy(<) else { throw SMJSON.invalid() }
            result[try Self.term(entry.key)] = found
        }
        return result
    }
    func counts(_ key: String) throws -> [String: Int] {
        guard let value = self[key] else { return [:] }
        guard case .fields(let entries) = value else { throw SMJSON.invalid() }
        var result = [String: Int](minimumCapacity: entries.count)
        for entry in entries {
            let reason = try Self.term(entry.key)
            guard case .integer(let number) = entry.value, let count = Int(exactly: number) else {
                throw SMJSON.invalid()
            }
            result[reason] = count
        }
        return result
    }
}
