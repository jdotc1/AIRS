import Foundation

/// A type as an `airs.swift-metadata` document writes it, taken apart as far as a page needs.
///
/// Nothing is interpreted. A form this parser does not take apart stays whole as `other`, and joining
/// the parts again gives the same text.
public indirect enum SwiftTypeText: Hashable, Sendable {
    /// `Main.Outer<Swift.Int>.Inner`: a level ends where an argument list ends.
    case nominal([Level])
    /// `T?`, and `T!` with `implicitlyUnwrapped`.
    case optional(SwiftTypeText, implicitlyUnwrapped: Bool)
    case array(SwiftTypeText)
    case dictionary(key: SwiftTypeText, value: SwiftTypeText)
    /// Also a type in parentheses, which is one element without a label.
    case tuple([Element])
    case pack([SwiftTypeText])
    /// Result `index` of the function or property that `owner` names, with the arguments of its context.
    case opaque(owner: String, index: String, arguments: [SwiftTypeText])
    case other(String)

    public struct Level: Hashable, Sendable {
        public let name: String
        public let arguments: [SwiftTypeText]

        public init(_ name: String, _ arguments: [SwiftTypeText] = []) {
            self.name = name
            self.arguments = arguments
        }
    }

    public struct Element: Hashable, Sendable {
        public let label: String?
        public let type: SwiftTypeText
        public let isVariadic: Bool

        public init(label: String? = nil, _ type: SwiftTypeText, isVariadic: Bool = false) {
            self.label = label
            self.type = type
            self.isVariadic = isVariadic
        }
    }

    public init(_ text: String) {
        var parser = SwiftTypeTextParser(text)
        self = parser.whole()
    }

    /// Also the elements that were kept whole only because a type may not be so deep.
    static func parsed(_ text: String) -> (type: SwiftTypeText, tooDeep: Set<String>) {
        var parser = SwiftTypeTextParser(text)
        let type = parser.whole()
        return (type, parser.tooDeep)
    }

    /// The name without any arguments, for a nominal type.
    public var name: String? {
        guard case .nominal(let levels) = self else { return nil }
        return levels.map(\.name).joined(separator: ".")
    }

    /// The arguments of the innermost level, for a nominal type.
    public var arguments: [SwiftTypeText] {
        guard case .nominal(let levels) = self else { return [] }
        return levels.last?.arguments ?? []
    }

    /// The text this value came from.
    public var text: String {
        var out = ""
        write(to: &out)
        return out
    }

    private func write(to out: inout String) {
        func list(_ types: [SwiftTypeText]) {
            for (index, type) in types.enumerated() {
                if index > 0 { out += ", " }
                type.write(to: &out)
            }
        }
        switch self {
        case .nominal(let levels):
            for (index, level) in levels.enumerated() {
                if index > 0 { out += "." }
                out += level.name
                if !level.arguments.isEmpty { out += "<"; list(level.arguments); out += ">" }
            }
        case .optional(let type, let implicitlyUnwrapped):
            type.write(to: &out)
            out += implicitlyUnwrapped ? "!" : "?"
        case .array(let type): out += "["; type.write(to: &out); out += "]"
        case .dictionary(let key, let value):
            out += "["; key.write(to: &out); out += " : "; value.write(to: &out); out += "]"
        case .tuple(let elements):
            out += "("
            for (index, element) in elements.enumerated() {
                if index > 0 { out += ", " }
                if let label = element.label { out += label + ": " }
                element.type.write(to: &out)
                if element.isVariadic { out += "..." }
            }
            out += ")"
        case .pack(let types): out += "Pack{"; list(types); out += "}"
        case .opaque(let owner, let index, let arguments):
            out += "<<opaque return type " + owner + ">>." + index
            if !arguments.isEmpty { out += "<"; list(arguments); out += ">" }
        case .other(let text): out += text
        }
    }
}

private struct SwiftTypeTextParser {
    private let bytes: [UInt8]
    private var at = 0
    /// What the parser notes on its way, behind one reference: a debug build copies the parser at each use of
    /// its text, and 200 levels of those copies must fit on 512 KB.
    private final class Notes {
        /// Something that needs an end has none. The parser goes to the end of the text and the type stays whole.
        var isUnterminated = false
        /// The depth of the deepest place in what has been read of the type at hand, its `?` counted.
        var deepest = 0
        /// The elements that were kept whole because of the limit.
        var tooDeep: Set<String> = []
    }
    private let notes = Notes()
    var tooDeep: Set<String> { notes.tooDeep }
    /// Deeper types stay whole, so a hostile name cannot exhaust the stack: the depth of the place of a type plus
    /// the height of what is read there is at most this.
    private static let depthLimit = 200

    init(_ text: String) { bytes = Array(text.utf8) }

    mutating func whole() -> SwiftTypeText {
        let type = self.type(0, inBrackets: false)
        return at == bytes.count && !notes.isUnterminated ? type : .other(slice(0, bytes.count))
    }

    /// One type, up to a character that ends it. When what follows is something else, the element is kept whole.
    private mutating func type(_ depth: Int, inBrackets: Bool) -> SwiftTypeText {
        let start = at, outer = notes.deepest
        notes.deepest = depth
        return finished(depth < Self.depthLimit ? simple(depth) : nil, from: start, depth, outer, inBrackets)
    }

    /// What was read at `depth`, with the `?` and `!` behind it, or the element from `start` whole.
    private mutating func finished(_ read: SwiftTypeText?, from start: Int, _ depth: Int, _ outer: Int,
                                   _ inBrackets: Bool) -> SwiftTypeText {
        var deep = depth >= Self.depthLimit
        if var result = read {
            while at < bytes.count, bytes[at] == 0x3F || bytes[at] == 0x21 { // ? !
                if notes.deepest >= Self.depthLimit { deep = true; break }
                result = .optional(result, implicitlyUnwrapped: bytes[at] == 0x21)
                at += 1
                notes.deepest += 1
            }
            if !deep && endsType(inBrackets: inBrackets) {
                notes.deepest = max(outer, notes.deepest)
                return result
            }
        }
        notes.deepest = max(outer, depth)
        at = start
        skipElement(inBrackets: inBrackets)
        let text = slice(start, at)
        if deep { notes.tooDeep.insert(text) }
        return .other(text)
    }

    private func endsType(inBrackets: Bool) -> Bool {
        guard at < bytes.count else { return true }
        switch bytes[at] {
        case 0x2C, 0x3E, 0x29, 0x5D, 0x7D: return true // , > ) ] }
        case 0x2E: return starts("...", at: at)
        case 0x20: return inBrackets && starts(" : ", at: at)
        default: return false
        }
    }

    private mutating func simple(_ depth: Int) -> SwiftTypeText? {
        guard at < bytes.count else { return nil }
        if starts("<<opaque return type ", at: at) { return opaque(depth) }
        if starts("Pack{", at: at) {
            at += 5
            guard let types = list(depth, close: 0x7D) else { return nil }
            return .pack(types)
        }
        switch bytes[at] {
        case 0x28 where !starts("(extension in ", at: at): return tuple(depth) // (
        case 0x5B: return bracketed(depth) // [
        case 0x2D, 0x30...0x39: return nil // an integer
        default: return nominal(depth)
        }
    }

    private mutating func opaque(_ depth: Int) -> SwiftTypeText? {
        let owner = at + 21
        var end = owner
        while end < bytes.count, !starts(">>.", at: end) { end = after(end) }
        guard end < bytes.count else { return unterminated() }
        at = end + 3
        let index = at
        while at < bytes.count, (0x30...0x39).contains(bytes[at]) { at += 1 }
        guard at > index else { return nil }
        let number = slice(index, at)
        guard let arguments = argumentList(depth) else { return nil }
        return .opaque(owner: slice(owner, end), index: number, arguments: arguments)
    }

    private mutating func tuple(_ depth: Int) -> SwiftTypeText? {
        at += 1
        var elements: [SwiftTypeText.Element] = []
        if at < bytes.count, bytes[at] == 0x29 { at += 1; return .tuple([]) }
        while true {
            let label = self.label()
            let element = type(depth + 1, inBrackets: false)
            let isVariadic = starts("...", at: at)
            if isVariadic { at += 3 }
            elements.append(.init(label: label, element, isVariadic: isVariadic))
            guard let more = separator(close: 0x29) else { return nil }
            if !more { return .tuple(elements) }
        }
    }

    /// A name and `: ` before the type of a tuple element.
    private mutating func label() -> String? {
        var end = at
        while end < bytes.count, isNameByte(bytes[end]) || bytes[end] == 0x60 { end = after(end) }
        guard end > at, starts(": ", at: end) else { return nil }
        defer { at = end + 2 }
        return slice(at, end)
    }

    private mutating func bracketed(_ depth: Int) -> SwiftTypeText? {
        at += 1
        let first = type(depth + 1, inBrackets: true)
        guard at < bytes.count else { return nil }
        if bytes[at] == 0x5D { at += 1; return .array(first) }
        guard starts(" : ", at: at) else { return nil }
        at += 3
        let value = type(depth + 1, inBrackets: false)
        guard at < bytes.count, bytes[at] == 0x5D else { return nil }
        at += 1
        return .dictionary(key: first, value: value)
    }

    private mutating func nominal(_ depth: Int) -> SwiftTypeText? {
        var levels: [SwiftTypeText.Level] = []
        var start = at
        if starts("(extension in ", at: at) {
            // The extended type can be written `[Swift.Int]` or `Swift.Int?`; it is part of the name.
            while at < bytes.count, !starts("):", at: at) { at = after(at) }
            guard at < bytes.count else { return unterminated() }
            at += 2
            if at < bytes.count, bytes[at] == 0x5B { at = matching(at) }
        }
        while true {
            if starts("related decl '", at: at) {
                at += 14
                while at < bytes.count, !starts("' for ", at: at) { at += 1 }
                guard at < bytes.count else { return unterminated() }
                at += 6
            }
            let name = at
            while at < bytes.count, isNameByte(bytes[at]) || bytes[at] == 0x60 { at = after(at) }
            if at < bytes.count, bytes[at] == 0x3F || bytes[at] == 0x21, starts(".", at: at + 1), starts("(extension in ", at: start) { at += 1 }
            else if at == name, !(at > start && bytes[at - 1] == 0x5D) { return nil }
            if at < bytes.count, bytes[at] == 0x3C { // <
                let text = slice(start, at)
                guard let arguments = argumentList(depth) else { return nil }
                levels.append(.init(text, arguments))
                guard at < bytes.count, bytes[at] == 0x2E, !starts("...", at: at) else { return .nominal(levels) }
                at += 1
                start = at
                continue
            }
            if at < bytes.count, bytes[at] == 0x2E, !starts("...", at: at) { at += 1; continue }
            levels.append(.init(slice(start, at)))
            return .nominal(levels)
        }
    }

    /// The arguments after a name, or none. `nil` when a list does not end.
    private mutating func argumentList(_ depth: Int) -> [SwiftTypeText]? {
        guard at < bytes.count, bytes[at] == 0x3C else { return [] }
        at += 1
        return list(depth, close: 0x3E)
    }

    private mutating func list(_ depth: Int, close: UInt8) -> [SwiftTypeText]? {
        if at < bytes.count, bytes[at] == close { at += 1; return close == 0x7D ? [] : nil }
        var types: [SwiftTypeText] = []
        while true {
            types.append(type(depth + 1, inBrackets: false))
            guard let more = separator(close: close) else { return nil }
            if !more { return types }
        }
    }

    /// `true` after `, `, `false` after the closing character, `nil` for anything else.
    private mutating func separator(close: UInt8) -> Bool? {
        if starts(", ", at: at) { at += 2; return true }
        guard at < bytes.count, bytes[at] == close else { return nil }
        at += 1
        return false
    }

    private func isNameByte(_ byte: UInt8) -> Bool {
        switch byte {
        case 0x30...0x39, 0x41...0x5A, 0x61...0x7A, 0x5F, 0x24, 0x80...: return true
        default: return false
        }
    }

    private mutating func unterminated() -> SwiftTypeText? {
        notes.isUnterminated = true
        at = bytes.count
        return nil
    }

    /// The position after the character at `position`, or after the raw identifier or the symbol that starts there.
    private mutating func after(_ position: Int) -> Int {
        var end = position + 1
        if bytes[position] == 0x60 {
            while end < bytes.count { if bytes[end] == 0x60 { return end + 1 }; end += 1 }
        } else if starts("«", at: position) {
            while end < bytes.count { if starts("»", at: end) { return end + 2 }; end += 1 }
        } else {
            return end
        }
        notes.isUnterminated = true
        return end
    }

    /// The position after the bracket that closes the one at `position`.
    private mutating func matching(_ position: Int) -> Int {
        var depth = 0, end = position
        while end < bytes.count {
            let byte = bytes[end]
            if byte == 0x2D, starts("->", at: end) { end += 2; continue }
            if byte == 0x28 || byte == 0x5B || byte == 0x7B || byte == 0x3C { depth += 1 }
            if byte == 0x29 || byte == 0x5D || byte == 0x7D || byte == 0x3E {
                depth -= 1
                if depth == 0 { return end + 1 }
            }
            end = after(end)
        }
        return end
    }

    private mutating func skipElement(inBrackets: Bool) {
        while at < bytes.count {
            let byte = bytes[at]
            if byte == 0x2D, starts("->", at: at) { at += 2; continue }
            if byte == 0x28 || byte == 0x5B || byte == 0x7B || byte == 0x3C { at = matching(at); continue }
            if byte == 0x29 || byte == 0x5D || byte == 0x7D || byte == 0x3E || byte == 0x2C { return }
            if inBrackets, starts(" : ", at: at) { return }
            if starts("...", at: at), at + 3 == bytes.count || bytes[at + 3] == 0x2C || bytes[at + 3] == 0x29 { return }
            at = after(at)
        }
    }

    private func starts(_ text: StaticString, at position: Int) -> Bool {
        let count = text.utf8CodeUnitCount
        guard position >= 0, position + count <= bytes.count else { return false }
        return text.withUTF8Buffer { buffer in
            for index in 0..<count where bytes[position + index] != buffer[index] { return false }
            return true
        }
    }

    private func slice(_ start: Int, _ end: Int) -> String { String(decoding: bytes[start..<end], as: UTF8.self) }
}
