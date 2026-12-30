import Foundation

/// Full and short names. `full` is the document's text; `short` leaves out what a reader of the module
/// would leave out, and changes nothing else.
public enum SwiftNameStyle {
    public enum Choice: String, Sendable, CaseIterable { case short, full }

    /// The names of one document that decide what can be left out.
    struct Index: Sendable {
        private(set) var modules: Set<SMBytes> = ["Swift", "__C", "__C_Synthesized"]
        private var topLevel: [SMBytes: Set<SMBytes>] = [:]
        /// The recorded protocol names by component; node 0 is in front of the module.
        private var paths: [(next: [SMBytes: Int], isProtocol: Bool)] = [([:], false)]
        /// A module and the at most 64 contexts of a chain.
        private static let longestPath = 65

        init() {}

        mutating func add(module: String) { modules.insert(SMBytes(module)) }

        /// A full name that the document records for a protocol.
        mutating func add(protocol name: String) {
            guard case .path(let parts, false)? = SwiftNameScanner.tokens(name).first,
                  parts.count > 1, parts.count <= Self.longestPath, parts.joined(separator: ".").isSame(name) else { return }
            var node = 0
            for part in parts {
                if let next = paths[node].next[SMBytes(part)] { node = next; continue }
                paths.append(([:], false))
                paths[node].next[SMBytes(part)] = paths.count - 1
                node = paths.count - 1
            }
            paths[node].isProtocol = true
        }

        /// Where the longest protocol name that starts at `start` ends, when a member follows it.
        func protocolEnd(in parts: [String], from start: Int) -> Int? {
            var node = 0, end: Int?
            for at in start..<max(start, parts.count - 1) {
                guard let next = paths[node].next[SMBytes(parts[at])] else { break }
                node = next
                if paths[node].isProtocol { end = at + 1 }
            }
            return end
        }

        /// A full name or a type text. `isName` says that its first component is a module.
        mutating func add(_ text: String, isName: Bool = false) {
            for case .path(let parts, false) in SwiftNameScanner.tokens(text) where parts.count > 1 {
                guard isName || !SwiftNameScanner.looksLikeParameter(parts[0]) else { continue }
                modules.insert(SMBytes(parts[0]))
                topLevel[SMBytes(parts[0]), default: []].insert(SMBytes(parts[1]))
            }
        }

        /// Whether `module` can be left out in front of `name`: always for the module of the entry, and for
        /// `Swift`, `__C` and the scope's further modules when no other of them has a top-level `name`.
        func leavesOut(_ module: String, before name: String, in scope: Scope) -> Bool {
            if scope.module?.isSame(module) == true { return true }
            var owners = scope.further
            owners.formUnion(["Swift", "__C"])
            guard owners.contains(SMBytes(module)) else { return false }
            if let own = scope.module { owners.insert(SMBytes(own)) }
            let written = SMBytes(name)
            return owners.count { topLevel[$0]?.contains(written) == true } <= 1
        }
    }

    struct Scope: Sendable {
        let choice: Choice
        /// The module of the entry that is being written.
        let module: String?
        /// Inside a protocol the parameter `A` is `Self`.
        var isProtocol = false
        /// Modules that short names leave out besides `Swift` and `__C`.
        var further: Set<SMBytes> = []
    }

    /// The runs of a type text, a name or a requirement. Joining them gives the text in the chosen style.
    static func runs(_ text: String, index: Index, scope: Scope) -> [SwiftDeclaration.Run] {
        var runs: [SwiftDeclaration.Run] = []
        // Neighbouring plain texts make one run. They are collected first: a name can hold any number.
        var plain = ""
        func flush() {
            if !plain.isEmpty { runs.append(.init(plain, .plain)) }
            plain = ""
        }
        func add(_ text: String, _ role: SwiftDeclaration.Role) {
            guard !text.isEmpty else { return }
            if role == .plain { return plain += text }
            flush()
            runs.append(.init(text, role))
        }
        let short = scope.choice == .short
        for token in SwiftNameScanner.tokens(text) {
            switch token {
            case .plain(let text): add(text, .plain)
            case .number(let text): add(text, .number)
            case .opaque(let text): add(short ? opaque(text, index: index, scope: scope) : text, .type)
            case .attribute(let text): add(text, .keyword)
            case .label(let text): add(text, text.isSame("Self") || SwiftNameScanner.looksLikeParameter(text) ? .parameter : .name)
            case .extensionOf(let module):
                if short, scope.module?.isSame(module) == true { continue }
                add("(", .plain); add("extension", .keyword); add(" ", .plain); add("in", .keyword); add(" ", .plain)
                add(module, .type); add("):", .plain)
            case .path(let parts, let isContinuation):
                if isContinuation {
                    add(parts.joined(separator: "."), .type)
                } else if parts[0].isSame("Self")
                    || (!index.modules.contains(SMBytes(parts[0])) && SwiftNameScanner.looksLikeParameter(parts[0])) {
                    add(scope.isProtocol && parts[0].isSame("A") ? "Self" : parts[0], .parameter)
                    var at = 1
                    while at < parts.count {
                        // `A.Swift.Sequence.Element`: the protocol's path stands in front of the member.
                        if short, let end = index.protocolEnd(in: parts, from: at) { at = end }
                        add(".", .plain)
                        add(parts[at], .type)
                        at += 1
                    }
                } else if parts.count == 1 {
                    add(parts[0], SwiftNameScanner.keywords.contains(SMBytes(parts[0])) ? .keyword : .type)
                } else {
                    let first = short && index.leavesOut(parts[0], before: parts[1], in: scope) ? 1 : 0
                    add(parts[first...].joined(separator: "."), .type)
                }
            }
        }
        flush()
        return runs
    }

    static func text(_ text: String, index: Index, scope: Scope) -> String {
        runs(text, index: index, scope: scope).map(\.text).joined()
    }

    /// `<<opaque return type of $s…>>.0` with the function in place of its symbol, when that can be read.
    private static func opaque(_ text: String, index: Index, scope: Scope) -> String {
        let start = "<<opaque return type of "
        guard text.begins(start), let end = text.utf8.firstRange(of: ">>".utf8),
              let function = SwiftOpaqueFunctionName.parse(
                  String(decoding: text.utf8[..<end.lowerBound].dropFirst(start.utf8.count), as: UTF8.self))
        else { return text }
        let path = function.type.isEmpty ? function.name : function.type + "." + function.name
        let first = String(decoding: path.utf8.prefix { $0 != 0x2E && $0 != 0x28 }, as: UTF8.self) // . (
        let module = index.leavesOut(function.module, before: first, in: scope) ? "" : function.module + "."
        return start + module + path + SwiftOpaqueFunctionName.origin(of: function)
            + String(decoding: text.utf8[end.lowerBound...], as: UTF8.self)
    }
}

/// Takes a text of the document apart into names and what stands between them. Backticks, guillemets
/// and `<<opaque … >>` stay whole. It does not recurse, so the depth of a type costs nothing.
enum SwiftNameScanner {
    enum Token: Equatable {
        /// A dotted path. A continuation follows a `.`, as `Inner` does in `Outer<A>.Inner`.
        case path([String], continuation: Bool)
        /// The `(extension in M):` in front of a name.
        case extensionOf(String)
        case opaque(String)
        case attribute(String)
        /// A name directly in front of `:`.
        case label(String)
        case number(String)
        case plain(String)
    }

    static let keywords: Set<SMBytes> = [
        "__owned", "__shared", "any", "async", "each", "inout", "isolated", "nonisolated", "nonsending",
        "repeat", "sending", "some", "throws", "unowned", "unsafe", "weak"
    ]

    /// `A`, `B1`, `AB`: the demangler's names for generic parameters.
    static func looksLikeParameter(_ name: String) -> Bool {
        var letters = 0, digits = 0
        for byte in name.utf8 {
            if (0x41...0x5A).contains(byte), digits == 0 { letters += 1 }
            else if (0x30...0x39).contains(byte), letters > 0 { digits += 1 }
            else { return false }
        }
        return letters > 0 && letters <= 3
    }

    static func tokens(_ text: String) -> [Token] {
        let bytes = Array(text.utf8)
        var tokens: [Token] = []
        var at = 0
        var plainStart = 0
        // A closer that was not found once is not there further on either, so it is not looked for again.
        var endsExtensions = true, endsParentheses = true

        func slice(_ start: Int, _ end: Int) -> String { String(decoding: bytes[start..<end], as: UTF8.self) }
        func starts(_ prefix: StaticString, _ position: Int) -> Bool {
            let count = prefix.utf8CodeUnitCount
            // Most positions differ in the first byte, which is asked at every byte of a name.
            guard position + count <= bytes.count, count == 0 || bytes[position] == prefix.utf8Start.pointee else { return false }
            return prefix.withUTF8Buffer { buffer in bytes[position..<position + count].elementsEqual(buffer) }
        }
        func find(_ text: StaticString, from: Int) -> Int? {
            var position = from
            while position < bytes.count {
                if starts(text, position) { return position }
                position += 1
            }
            return nil
        }
        func isNameByte(_ position: Int) -> Bool {
            switch bytes[position] {
            case 0x30...0x39, 0x41...0x5A, 0x61...0x7A, 0x5F, 0x24: return true
            case 0x80...: return !starts("«", position) && !starts("»", position)
            default: return false
            }
        }
        /// The end of the component that starts at `position`, or `position` when none does.
        func component(_ position: Int) -> Int {
            guard position < bytes.count else { return position }
            if bytes[position] == 0x60 { // `
                return bytes[(position + 1)...].firstIndex(of: 0x60).map { $0 + 1 } ?? bytes.count
            }
            if starts("«", position) { return find("»", from: position + 2).map { $0 + 2 } ?? bytes.count }
            var end = position
            while end < bytes.count, isNameByte(end) { end += 1 }
            return end
        }
        func emit(_ token: Token, from start: Int, to end: Int) {
            if plainStart < start { tokens.append(.plain(slice(plainStart, start))) }
            tokens.append(token)
            at = end
            plainStart = end
        }

        while at < bytes.count {
            let byte = bytes[at]
            if starts("<<opaque return type ", at) {
                var end = find(">>", from: at + 21).map { $0 + 2 } ?? bytes.count
                if starts(".", end) {
                    end += 1
                    while end < bytes.count, (0x30...0x39).contains(bytes[end]) { end += 1 }
                }
                emit(.opaque(slice(at, end)), from: at, to: end)
            } else if endsExtensions, starts("(extension in ", at) {
                if let close = find("):", from: at + 14) {
                    emit(.extensionOf(slice(at + 14, close)), from: at, to: close + 2)
                } else {
                    endsExtensions = false
                }
            } else if byte == 0x40 { // @
                var end = component(at + 1)
                let name = slice(at + 1, end)
                if ["Sendable", "autoclosure", "escaping"].contains(where: { name.isSame($0) }) {
                    emit(.attribute(slice(at, end)), from: at, to: end)
                } else if endsParentheses, ["convention", "isolated"].contains(where: { name.isSame($0) }) {
                    if let close = find(")", from: end) {
                        end = close + 1
                        emit(.attribute(slice(at, end)), from: at, to: end)
                    } else {
                        endsParentheses = false
                    }
                } else {
                    at += 1 // a global actor: the `@`, then its name
                }
            } else if component(at) > at {
                let start = at
                var end = component(at)
                if (0x30...0x39).contains(byte) {
                    let from = start > 0 && bytes[start - 1] == 0x2D ? start - 1 : start
                    emit(.number(slice(from, end)), from: from, to: end)
                    continue
                }
                var parts = [slice(start, end)]
                while starts(".", end), component(end + 1) > end + 1 {
                    let next = component(end + 1)
                    parts.append(slice(end + 1, next))
                    end = next
                }
                let isContinuation = start > 0 && bytes[start - 1] == 0x2E // .
                if parts.count == 1, !isContinuation, starts(":", end) {
                    emit(.label(parts[0]), from: start, to: end)
                } else {
                    emit(.path(parts, continuation: isContinuation), from: start, to: end)
                }
            } else {
                at += 1
            }
        }
        if plainStart < bytes.count { tokens.append(.plain(slice(plainStart, bytes.count))) }
        return tokens
    }
}
