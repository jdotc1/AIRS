/// Which function or property an opaque result type belongs to, read from the symbol of its descriptor.
///
/// Only the context, the name and the labels are taken. The types that follow are walked just far enough
/// to count the parameters of a function without labels, which the symbol does not say otherwise.
public enum SwiftOpaqueFunctionName {
    /// `$s7SwiftUI4ViewPAAE5sheet…FQOMQ` is `sheet(isPresented:onDismiss:content:)` in an extension of `View`.
    /// `module` and `type` are those of the extended type; `declaringModule` is the module of the function,
    /// which is another one for an extension in another module, and empty when it cannot be read.
    /// `type` is empty for a function of a module. `nil` for anything that cannot be read.
    public static func parse(_ symbol: String)
        -> (module: String, type: String, isProtocolExtension: Bool, name: String, declaringModule: String)? {
        var bytes = Array(symbol.utf8)
        if bytes.first == 0x5F { bytes.removeFirst() }
        guard bytes.count <= 65_536, bytes.starts(with: "$s".utf8), bytes.suffix(4).elementsEqual("QOMQ".utf8) else { return nil }
        bytes.removeLast(4)
        if bytes.last == 0x5A { bytes.removeLast() } // Z: a static member
        let isProperty = bytes.suffix(2).elementsEqual("vp".utf8)
        guard isProperty || bytes.last == 0x46 else { return nil } // F
        var walk = SwiftSymbolWalk(bytes, at: 2)
        return walk.declaration(isProperty: isProperty)
    }

    /// ` from M` for a function that another module than that of the extended type declares, else nothing.
    /// The parts of SwiftUI count as one module.
    static func origin(of function: (module: String, type: String, isProtocolExtension: Bool, name: String,
                                     declaringModule: String)) -> String {
        let parts = [function.module, function.declaringModule].map { $0.isSame("SwiftUICore") ? "SwiftUI" : $0 }
        return parts[1].isEmpty || parts[0].isSame(parts[1]) ? "" : " from " + function.declaringModule
    }
}

/// The part of the mangling grammar that a signature needs: what each operator takes and leaves, not what it means.
private struct SwiftSymbolWalk {
    private enum Item {
        case name(String), module(String), type, proto, tuple(Int), emptyList, first, variadic, mark
    }

    private let bytes: [UInt8]
    private var at: Int
    private var stack: [Item] = []
    private var substitutions: [Item] = []
    private var words: [String] = []
    private static let itemLimit = 4_096

    init(_ bytes: [UInt8], at: Int) {
        self.bytes = bytes
        self.at = at
    }

    mutating func declaration(isProperty: Bool)
        -> (module: String, type: String, isProtocolExtension: Bool, name: String, declaringModule: String)? {
        let module: String
        if take("s") { module = "Swift" } else if take("So") { module = "__C" } else {
            guard let name = identifier() else { return nil }
            module = name
        }
        var types: [String] = [], inProtocol = false, isExtended = false
        var declaring = module, canHaveRequirements = true
        while true {
            if !types.isEmpty, !isExtended, peek == "A" || peek == "s" {
                guard let extending = skipExtension() else { return nil }
                (declaring, isExtended) = (extending, true)
                continue
            }
            guard let next = identifier() else { return nil }
            if let kind = peek, "COVP".contains(kind) {
                at += 1
                types.append(next)
                (inProtocol, isExtended) = (kind == "P", false) // an extension can declare a nested type
                substitutions.append(inProtocol ? .proto : .type)
            } else if !isExtended, !types.isEmpty, take("E") {
                (declaring, isExtended) = (next, true) // the extension is declared in another module
            } else {
                var member = self
                if let labels = member.labels(isProperty: isProperty) {
                    let name = isProperty ? next : next + "(" + labels.map { $0 + ":" }.joined() + ")"
                    return (module, types.joined(separator: "."), inProtocol && isExtended, name, declaring)
                }
                // Otherwise `next` can be the module of an extension with requirements, which come before its `E`.
                guard canHaveRequirements, !isExtended, !types.isEmpty, skipExtension() != nil else { return nil }
                (declaring, isExtended, canHaveRequirements) = (next, true, false)
            }
        }
    }

    /// What follows the name of a member. A property has no labels.
    private mutating func labels(isProperty: Bool) -> [String]? {
        skipDiscriminator()
        var labels: [String] = []
        if isProperty {
            guard peek == "Q" else { return nil }
        } else if take("y") {
            guard let count = parameterCount(), count > 0, count <= 64 else { return nil }
            labels = Array(repeating: "_", count: count)
        } else {
            // A label can be written like the start of a type, so the labels end where a result
            // and as many parameters as there are labels can be read.
            while true {
                var trial = self
                if trial.parameterCount() == labels.count { break }
                guard labels.count < 64, let label = label() else { return nil }
                labels.append(label)
            }
        }
        return labels
    }

    private mutating func label() -> String? {
        if take("_") { return "_" }
        // A label that repeats an earlier name is a substitution of one letter.
        if peek == "A", at + 1 < bytes.count, isUpper(bytes[at + 1]) {
            let entry = Int(bytes[at + 1]) - 0x41
            guard entry < substitutions.count, case .name(let name) = substitutions[entry] else { return nil }
            at += 2
            return name
        }
        return identifier()
    }

    /// The result and the parameters come first; what follows them does not change their number.
    private mutating func parameterCount() -> Int? {
        stack = []
        while at < bytes.count {
            if let next = peek, next == "F" || next == "R" || next == "l" || next == "r" {
                // A requirement starts with what it names, above the two items that count here.
                guard stack.count >= 2 else { return nil }
                switch stack[0] { // the result: a label here means the labels have not ended
                case .type, .tuple: break
                default: return nil
                }
                switch stack[1] {
                case .emptyList: return 0
                case .tuple(let count): return count
                default: return 1
                }
            }
            guard step() else { return nil }
        }
        return nil
    }

    /// From the module of an extension up to its `E`, over the requirements of a constrained one. Returns
    /// the module, empty when it is written in a way that is not read, and `nil` when there is no `E`.
    private mutating func skipExtension() -> String? {
        stack = []
        var module: String?
        while at < bytes.count {
            if take("E") { return module ?? "" }
            if take("R") {
                while let next = peek, "stbzpBc".contains(next) { at += 1 }
                if take("d") { guard index() != nil, index() != nil else { return nil } }
                else if let next = peek, next == "_" || next.isNumber { guard index() != nil else { return nil } }
            } else if take("r") {
                while let next = peek, next != "l" { at += 1 }
                guard take("l") else { return nil }
            } else if take("l") {
                continue
            } else if !step() {
                return nil
            }
            if module == nil {
                switch stack.first {
                case .name(let name)?, .module(let name)?: module = name
                default: break
                }
            }
        }
        return nil
    }

    private var peek: Character? { at < bytes.count ? Character(UnicodeScalar(bytes[at])) : nil }

    private mutating func take(_ text: String) -> Bool {
        guard bytes[at...].starts(with: text.utf8) else { return false }
        at += text.utf8.count
        return true
    }

    private mutating func number() -> Int? {
        var value = 0, digits = 0
        while at < bytes.count, (0x30...0x39).contains(bytes[at]) {
            value = value * 10 + Int(bytes[at] - 0x30)
            guard value <= 65_536 else { return nil }
            at += 1
            digits += 1
        }
        return digits > 0 ? value : nil
    }

    /// `_` is 0 and `<n>_` is n + 1.
    private mutating func index() -> Int? {
        if take("_") { return 0 }
        guard let value = number(), take("_") else { return nil }
        return value + 1
    }

    private mutating func run(_ count: Int) -> [UInt8]? {
        guard count > 0, at + count <= bytes.count else { return nil }
        defer { at += count }
        return Array(bytes[at..<(at + count)])
    }

    /// An identifier, with word substitution. Punycode is not read.
    private mutating func identifier() -> String? {
        guard at < bytes.count, (0x30...0x39).contains(bytes[at]), !bytes[at...].starts(with: "00".utf8) else { return nil }
        var substituting = take("0")
        var result = ""
        repeat {
            while substituting, at < bytes.count, isLetter(bytes[at]) {
                let byte = bytes[at]
                at += 1
                let word = Int(byte | 0x20) - 0x61
                guard word < words.count else { return nil }
                result += words[word]
                guard result.utf8.count <= 4_096 else { return nil }
                if byte < 0x61 { substituting = false }
            }
            if take("0") { break }
            guard let count = number(), let characters = run(count) else { return nil }
            addWords(characters)
            result += String(decoding: characters, as: UTF8.self)
        } while substituting
        guard !result.isEmpty, result.utf8.count <= 4_096 else { return nil }
        substitutions.append(.name(result))
        return result
    }

    private mutating func addWords(_ characters: [UInt8]) {
        var start: Int?
        for position in 0...characters.count {
            let byte: UInt8 = position < characters.count ? characters[position] : 0x5F
            if let first = start {
                let ends = byte == 0x5F || (isUpper(byte) && !isUpper(characters[position - 1]))
                if ends {
                    if position - first >= 2, words.count < 26 {
                        words.append(String(decoding: characters[first..<position], as: UTF8.self))
                    }
                    start = nil
                }
            }
            if start == nil, position < characters.count, byte != 0x5F, !(0x30...0x39).contains(byte) { start = position }
        }
    }

    private func isUpper(_ byte: UInt8) -> Bool { (0x41...0x5A).contains(byte) }
    private func isLetter(_ byte: UInt8) -> Bool { isUpper(byte) || (0x61...0x7A).contains(byte) }

    private mutating func skipDiscriminator() {
        let mark = (at, substitutions.count, words.count)
        if identifier() != nil, take("LL") { return }
        at = mark.0
        substitutions.removeLast(substitutions.count - mark.1)
        words.removeLast(words.count - mark.2)
    }

    private mutating func pop() -> Item? { stack.popLast() }

    private mutating func push(_ item: Item, remembered: Bool = false) {
        stack.append(item)
        if remembered { substitutions.append(item) }
    }

    /// A protocol is one item, or a name and then a context.
    private mutating func popProtocol() {
        if case .proto? = pop() { return }
        _ = pop()
    }

    private mutating func popMember() {
        if case .proto? = stack.last { _ = pop() }
        _ = pop()
    }

    /// One operator. `false` for one that this walk does not know.
    private mutating func step() -> Bool {
        guard at < bytes.count, stack.count < Self.itemLimit, substitutions.count < Self.itemLimit else { return false }
        if (0x30...0x39).contains(bytes[at]) {
            guard let name = identifier() else { return false }
            stack.append(.name(name))
            return true
        }
        let character = Character(UnicodeScalar(bytes[at]))
        at += 1
        switch character {
        case "A": return substitute()
        case "S": return standard()
        case "s": push(.module("Swift"))
        case "y": push(.emptyList)
        case "_": push(.first)
        case "d": push(.variadic)
        case "x": push(.type)
        case "q":
            if take("z") || take("s") { push(.type); return true }
            if take("d") { guard index() != nil, index() != nil else { return false } }
            else { guard index() != nil else { return false } }
            push(.type)
        case "C", "O", "V", "a":
            _ = pop(); _ = pop()
            push(.type, remembered: true)
        case "P":
            _ = pop(); _ = pop()
            push(.proto, remembered: true)
        case "E":
            _ = pop(); _ = pop()
            push(.type)
        case "G":
            while let item = pop() { if case .emptyList = item { break } }
            _ = pop()
            push(.type, remembered: true)
        case "t": return tuple()
        case "K": push(.mark)
        case "z", "h", "n": break
        case "Y":
            if take("c") || take("K") { _ = pop(); push(.mark) }
            else if take("a") || take("b") || take("A") || take("C") || take("T") { push(.mark) }
            else if !(take("i") || take("u")) { return false }
        case "X":
            if take("E") || take("B") || take("L") || take("C") || take("K") || take("A") { function() }
            else if take("l") { return existential() }
            else if take("p") { _ = pop(); push(.type) }
            else if !(take("o") || take("u") || take("w")) { return false }
        case "c": function()
        case "p": return existential()
        case "m": _ = pop(); push(.type)
        case "Q": return dependent()
        default: return false
        }
        return true
    }

    private mutating func function() {
        while case .mark? = stack.last { _ = pop() }
        _ = pop(); _ = pop()
        push(.type)
    }

    private mutating func existential() -> Bool {
        if case .emptyList? = stack.last { _ = pop() } else {
            var isFirst = false
            while !isFirst {
                if case .first? = stack.last { _ = pop(); isFirst = true }
                guard !stack.isEmpty else { return false }
                popProtocol()
            }
        }
        push(.type)
        return true
    }

    private mutating func tuple() -> Bool {
        var count = 0
        if case .emptyList? = stack.last { _ = pop() } else {
            var isFirst = false
            while !isFirst {
                if case .first? = stack.last { _ = pop(); isFirst = true }
                if case .variadic? = stack.last { _ = pop() }
                if case .name? = stack.last { _ = pop() } // the label
                guard pop() != nil else { return false }
                count += 1
            }
        }
        push(.tuple(count))
        return true
    }

    private mutating func dependent() -> Bool {
        if take("r") { push(.type); return true }
        if take("p") { // a pack expansion: the count and the pattern
            guard pop() != nil, pop() != nil else { return false }
            push(.type)
            return true
        }
        if take("R") { guard index() != nil else { return false }; push(.type); return true }
        if take("P") {
            guard pop() != nil, pop() != nil else { return false }
            push(.type)
            return true
        }
        let isList: Bool, hasParameter: Bool
        if take("z") { (isList, hasParameter) = (false, false) }
        else if take("Z") { (isList, hasParameter) = (true, false) }
        else if take("y") { (isList, hasParameter) = (false, true) }
        else if take("Y") { (isList, hasParameter) = (true, true) }
        else if take("x") { _ = pop(); (isList, hasParameter) = (false, false) }
        else if take("X") { _ = pop(); (isList, hasParameter) = (true, false) }
        else { return false }
        if hasParameter {
            if !(take("z") || take("s")) {
                if take("d") { guard index() != nil, index() != nil else { return false } }
                else { guard index() != nil else { return false } }
            }
        }
        if isList {
            var isFirst = false
            while !isFirst {
                if case .first? = stack.last { _ = pop(); isFirst = true }
                guard !stack.isEmpty else { return false }
                popMember()
            }
        } else {
            popMember()
        }
        push(.type, remembered: true)
        return true
    }

    private mutating func substitute() -> Bool {
        while at < bytes.count {
            let count = number()
            guard at < bytes.count else { return false }
            let byte = bytes[at]
            at += 1
            if byte == 0x5F { // A_ is entry 26, A<n>_ entry n + 27
                let entry = count.map { $0 + 27 } ?? 26
                guard entry < substitutions.count else { return false }
                push(substitutions[entry])
                return true
            }
            guard isLetter(byte) else { return false }
            let entry = Int(byte | 0x20) - 0x61
            let copies = max(count ?? 1, 1)
            guard entry < substitutions.count, copies <= 2_048, stack.count + copies <= Self.itemLimit else { return false }
            for _ in 0..<copies { push(substitutions[entry]) }
            if isUpper(byte) { return true }
        }
        return false
    }

    /// `S` and a letter: a type or protocol of the standard library.
    private mutating func standard() -> Bool {
        if take("o") || take("C") { push(.module("__C")); return true }
        if take("g") { _ = pop(); push(.type, remembered: true); return true }
        let copies = max(number() ?? 1, 1)
        let isConcurrency = take("c")
        guard at < bytes.count, copies <= 2_048, stack.count + copies <= Self.itemLimit else { return false }
        let letter = Character(UnicodeScalar(bytes[at]))
        at += 1
        let protocols = isConcurrency ? "AFIfhi" : "BEFGHKLMQTUXYZejklmtxyz"
        let types = isConcurrency ? "CEGJMPSTcegst" : "ADIJNOPRSVWabdfhinpqrsuvw"
        guard protocols.contains(letter) || types.contains(letter) else { return false }
        for _ in 0..<copies { push(protocols.contains(letter) ? .proto : .type) }
        return true
    }
}
