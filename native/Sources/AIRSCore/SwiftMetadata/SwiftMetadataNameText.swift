import Foundation

/// A value and what its text needs. Children are made before their owners, so length, simplicity and text
/// never need recursion along the depth of a value.
struct SMNode {
    enum Kind {
        /// An identifier or module; `length` may exceed the retained text.
        case word(String, length: Int)
        case nominal(parent: Int, name: String, length: Int, arguments: [Int], bound: Bool)
        /// A nominal type whose name is in guillemets has no levels.
        case symbolNamed(String, arguments: [Int])
        case protocolType(parent: Int, name: String, length: Int)
        case extensionContext(module: Int, type: Int)
        case opaque(parent: Int?, symbol: String)
        case parameter(depth: Int, index: Int)
        case selfParameter
        case member(base: Int, protocolType: Int?, name: Int)
        case tuple([(label: Int?, type: Int, variadic: Bool)])
        case pack([Int])
        case expansion(Int)
        case integer(Int)
        case builtin(String)
        case builtinVector(count: Int, element: Int)
        case builtinArray(count: Int, element: Int)
        case existential(protocols: [Int], anyObject: Bool, superclass: Int?)
        case constrained(base: Int, requirements: [Int])
        case sameType(subject: Int, type: Int)
        case inverse(subject: Int, escapable: Bool)
        case metatype(Int)
        case existentialMetatype(Int)
        case modifier(String, Int)
        /// Stored apart, so that the many other values stay small.
        indirect case function(prefix: String, isolation: String, actor: Int?, sendable: Bool, parameters: Int?,
                               isAsync: Bool, throwing: Bool, thrown: Int?, sending: Bool, result: Int?)
        case opaqueResult(opaque: Int, index: Int, arguments: [Int])
        /// Conformances are parsed and dropped.
        case dropped
    }
    /// `rest` is a child without its first piece.
    enum Part { case text(String, Int), child(Int), rest(Int) }
    let kind: Kind
    let length: Int
    let simple: Bool
    /// A context that has generic arguments at any level.
    let bound: Bool
}

struct SMGraph {
    static let textLimit = 262_144
    /// Values and the parts they list, held at one time. Only what later names need is kept, so real images
    /// stay far below.
    static let limit = 1 << 22
    private(set) var nodes: [SMNode] = []
    private(set) var held = 0

    subscript(_ index: Int) -> SMNode { nodes[index] }
    var count: Int { nodes.count }
    mutating func truncate(to count: Int) {
        for index in count..<nodes.count { held -= Self.size(nodes[index].kind) }
        nodes.removeLast(nodes.count - count)
    }

    func requireRoom() throws {
        if held > Self.limit { throw SwiftMetadataRefusal(code: "workLimit") }
    }

    /// One for the value and one for each part of a list in it.
    private static func size(_ kind: SMNode.Kind) -> Int {
        switch kind {
        case .nominal(_, _, _, let parts, _), .symbolNamed(_, let parts), .pack(let parts), .existential(let parts, _, _),
             .constrained(_, let parts), .opaqueResult(_, _, let parts): 1 + parts.count
        case .tuple(let elements): 1 + elements.count
        default: 1
        }
    }

    /// Drops everything made since `mark` except `root` and what it is made of, and returns where `root` is now.
    mutating func compact(from mark: Int, keeping root: Int) -> Int {
        guard root >= mark else { truncate(to: mark); return root }
        // The new place of each value, counted from `mark`. An owner always comes after its children.
        var places = [Int?](repeating: nil, count: root - mark + 1)
        places[root - mark] = root
        for index in stride(from: root, through: mark, by: -1) where places[index - mark] != nil {
            for child in Self.children(nodes[index].kind) where child >= mark { places[child - mark] = child }
        }
        var next = mark
        for index in mark...root where places[index - mark] != nil {
            let node = nodes[index]
            let kind = Self.map(node.kind) { $0 < mark ? $0 : places[$0 - mark] ?? $0 }
            held += Self.size(kind) - Self.size(nodes[next].kind)
            nodes[next] = .init(kind: kind, length: node.length, simple: node.simple, bound: node.bound)
            places[index - mark] = next
            next += 1
        }
        truncate(to: next)
        return next - 1
    }

    mutating func word(_ text: String) -> Int { add(.word(text, length: text.utf8.count)) }

    mutating func add(_ kind: SMNode.Kind) -> Int {
        var length = 0
        let simple = spell(kind) { part in
            let size: Int = switch part {
            case .text(_, let size): size
            case .child(let index): nodes[index].length
            case .rest(let index): nodes[index].length - Self.builtin.utf8.count
            }
            length = min(1 << 40, length + min(size, 1 << 40))
        }
        let bound = switch kind {
        case .nominal(let parent, _, _, let arguments, let bound): bound || !arguments.isEmpty || nodes[parent].bound
        case .symbolNamed(_, let arguments): !arguments.isEmpty
        case .protocolType(let parent, _, _): nodes[parent].bound
        case .extensionContext(_, let type): nodes[type].bound
        default: false
        }
        nodes.append(.init(kind: kind, length: length, simple: simple, bound: bound))
        held += Self.size(kind)
        return nodes.count - 1
    }

    /// Gives the pieces of a value's text in order. The result says that a suffix needs no parentheses.
    private func spell(_ kind: SMNode.Kind, _ piece: (SMNode.Part) -> Void) -> Bool {
        var simple = false
        func lit(_ value: String) { piece(.text(value, value.utf8.count)) }
        func child(_ index: Int) { piece(.child(index)) }
        func list(_ items: [Int], _ separator: String) {
            for (position, item) in items.enumerated() { if position > 0 { lit(separator) }; child(item) }
        }
        func wrapped(_ index: Int) {
            if nodes[index].simple { child(index) } else { lit("("); child(index); lit(")") }
        }
        switch kind {
        case .word(let text, let length): piece(.text(text, length))
        case .nominal(let parent, let name, let length, let arguments, _):
            simple = true
            let sugar = swiftType(parent)
            if sugar && arguments.count == 1 && (name == "Optional" || name == "ImplicitlyUnwrappedOptional") {
                wrapped(arguments[0]); lit(name == "Optional" ? "?" : "!")
            } else if sugar && name == "Array" && arguments.count == 1 {
                lit("["); child(arguments[0]); lit("]")
            } else if sugar && name == "Dictionary" && arguments.count == 2 {
                lit("["); child(arguments[0]); lit(" : "); child(arguments[1]); lit("]")
            } else {
                child(parent); lit("."); piece(.text(name, length))
                if !arguments.isEmpty { lit("<"); list(arguments, ", "); lit(">") }
            }
        case .symbolNamed(let text, let arguments):
            simple = true
            lit(text)
            if !arguments.isEmpty { lit("<"); list(arguments, ", "); lit(">") }
        case .protocolType(let parent, let name, let length):
            child(parent); lit("."); piece(.text(name, length))
        case .extensionContext(let module, let type):
            lit("(extension in "); child(module); lit("):"); child(type)
        case .opaque(let parent, let symbol):
            if let parent { lit("<<opaque return type in "); child(parent); lit(">>") }
            else { lit("<<opaque return type of "); lit(symbol); lit(">>") }
        case .parameter(let depth, let index):
            simple = true
            lit(Self.parameterName(depth: depth, index: index))
        case .selfParameter: simple = true; lit("Self")
        case .member(let base, let protocolType, let name):
            simple = true
            child(base); lit(".")
            if let protocolType { child(protocolType); lit(".") }
            child(name)
        case .tuple(let elements):
            simple = true
            lit("(")
            for (position, element) in elements.enumerated() {
                if position > 0 { lit(", ") }
                if let label = element.label { child(label); lit(": ") }
                child(element.type)
                if element.variadic { lit("...") }
            }
            lit(")")
        case .pack(let items): simple = true; lit("Pack{"); list(items, ", "); lit("}")
        case .expansion(let pattern): lit("repeat "); child(pattern)
        case .integer(let value): simple = true; lit(String(value))
        case .builtin(let name): simple = true; lit(Self.builtin); lit(name)
        case .builtinVector(let count, let element):
            // The element is one of these two kinds, and is written without its prefix.
            simple = true; lit(Self.builtin); lit("Vec\(count)x"); piece(.rest(element))
        case .builtinArray(let count, let element):
            simple = true
            lit("Builtin.FixedArray<"); child(count); lit(", "); child(element); lit(">")
        case .existential(let protocols, let anyObject, let superclass):
            simple = superclass == nil && (anyObject ? protocols.isEmpty : protocols.count <= 1)
            var items = protocols
            if let superclass { items.insert(superclass, at: 0) }
            list(items, " & ")
            if anyObject { if !items.isEmpty { lit(" & ") }; lit("Swift.AnyObject") }
            else if items.isEmpty { lit("Any") }
        case .constrained(let base, let requirements):
            lit("any "); child(base); lit("<"); list(requirements, ", "); lit(">")
        case .sameType(let subject, let type): child(subject); lit(" == "); child(type)
        case .inverse(let subject, let escapable):
            child(subject); lit(escapable ? ": ~Swift.Escapable" : ": ~Swift.Copyable")
        case .metatype(let type):
            simple = true
            var protocolMetatype = false
            switch nodes[type].kind {
            case .existential, .existentialMetatype: protocolMetatype = true
            default: break
            }
            wrapped(type); lit(protocolMetatype ? ".Protocol" : ".Type")
        case .existentialMetatype(let type): simple = true; child(type); lit(".Type")
        case .modifier(let word, let type): lit(word); lit(" "); child(type)
        case .function(let prefix, let isolation, let actor, let sendable, let parameters, let isAsync,
                       let throwing, let thrown, let sending, let result):
            lit(prefix); lit(isolation)
            if let actor { lit("@"); child(actor); lit(" ") }
            if sendable { lit("@Sendable ") }
            if let parameters {
                if case .tuple = nodes[parameters].kind { child(parameters) } else { lit("("); child(parameters); lit(")") }
            } else { lit("()") }
            if isAsync { lit(" async") }
            if let thrown { lit(" throws("); child(thrown); lit(")") } else if throwing { lit(" throws") }
            lit(" -> ")
            if sending { lit("sending ") }
            if let result { child(result) } else { lit("()") }
        case .opaqueResult(let opaque, let index, let arguments):
            child(opaque); lit("."); lit(String(index))
            if !arguments.isEmpty { lit("<"); list(arguments, ", "); lit(">") }
        case .dropped: break
        }
        return simple
    }

    private static let builtin = "Builtin."

    private func swiftType(_ parent: Int) -> Bool {
        if case .word(let name, _) = nodes[parent].kind { return name == "Swift" }
        return false
    }

    static func parameterName(depth: Int, index: Int) -> String {
        var name = String(UnicodeScalar(UInt8(65 + index % 26)))
        var rest = index / 26
        while rest != 0 { name.append(Character(UnicodeScalar(UInt8(65 + rest % 26)))); rest /= 26 }
        return depth == 0 ? name : name + String(depth)
    }

    /// The text of a value whose length the limit allows.
    func text(_ root: Int, _ work: inout SMWork) throws -> String {
        guard nodes[root].length <= Self.textLimit else { throw SMDeclined("textLimit") }
        try work.add(text: nodes[root].length)
        var result: [UInt8] = []
        result.reserveCapacity(nodes[root].length)
        var stack: [SMNode.Part] = [.child(root)]
        var parts: [SMNode.Part] = []
        while let part = stack.popLast() {
            parts.removeAll(keepingCapacity: true)
            switch part {
            case .text(let value, _): result.append(contentsOf: value.utf8)
            case .child(let index), .rest(let index): _ = spell(nodes[index].kind) { parts.append($0) }
            }
            if case .rest = part { parts.removeFirst() }
            stack.append(contentsOf: parts.reversed())
        }
        return String(decoding: result, as: UTF8.self)
    }

    static func children(_ kind: SMNode.Kind) -> [Int] {
        var found: [Int] = []
        _ = map(kind) { found.append($0); return $0 }
        return found
    }

    static func map(_ kind: SMNode.Kind, _ change: (Int) -> Int) -> SMNode.Kind {
        switch kind {
        case .word, .parameter, .selfParameter, .integer, .builtin, .dropped: kind
        case .nominal(let parent, let name, let length, let arguments, let bound):
            .nominal(parent: change(parent), name: name, length: length, arguments: arguments.map(change), bound: bound)
        case .symbolNamed(let text, let arguments): .symbolNamed(text, arguments: arguments.map(change))
        case .protocolType(let parent, let name, let length): .protocolType(parent: change(parent), name: name, length: length)
        case .extensionContext(let module, let type): .extensionContext(module: change(module), type: change(type))
        case .opaque(let parent, let symbol): .opaque(parent: parent.map(change), symbol: symbol)
        case .member(let base, let protocolType, let name):
            .member(base: change(base), protocolType: protocolType.map(change), name: change(name))
        case .tuple(let elements):
            .tuple(elements.map { (label: $0.label.map(change), type: change($0.type), variadic: $0.variadic) })
        case .pack(let items): .pack(items.map(change))
        case .expansion(let pattern): .expansion(change(pattern))
        case .builtinVector(let count, let element): .builtinVector(count: count, element: change(element))
        case .builtinArray(let count, let element): .builtinArray(count: change(count), element: change(element))
        case .existential(let protocols, let anyObject, let superclass):
            .existential(protocols: protocols.map(change), anyObject: anyObject, superclass: superclass.map(change))
        case .constrained(let base, let requirements):
            .constrained(base: change(base), requirements: requirements.map(change))
        case .sameType(let subject, let type): .sameType(subject: change(subject), type: change(type))
        case .inverse(let subject, let escapable): .inverse(subject: change(subject), escapable: escapable)
        case .metatype(let type): .metatype(change(type))
        case .existentialMetatype(let type): .existentialMetatype(change(type))
        case .modifier(let word, let type): .modifier(word, change(type))
        case .function(let prefix, let isolation, let actor, let sendable, let parameters, let isAsync,
                       let throwing, let thrown, let sending, let result):
            .function(prefix: prefix, isolation: isolation, actor: actor.map(change), sendable: sendable,
                      parameters: parameters.map(change), isAsync: isAsync, throwing: throwing,
                      thrown: thrown.map(change), sending: sending, result: result.map(change))
        case .opaqueResult(let opaque, let index, let arguments):
            .opaqueResult(opaque: change(opaque), index: index, arguments: arguments.map(change))
        }
    }

    /// Every node reachable from `root`, each once, children before owners.
    func reachable(_ root: Int) -> [Int] {
        var seen = Set<Int>([root])
        var stack = [root]
        while let index = stack.popLast() {
            for child in Self.children(nodes[index].kind) where seen.insert(child).inserted { stack.append(child) }
        }
        // A node is always made after its children.
        return seen.sorted()
    }

    /// The value with each parameter of depth 0 replaced by the argument of its index.
    mutating func substituting(_ root: Int, _ arguments: [Int], _ work: inout SMWork) throws -> Int {
        var replacement: [Int: Int] = [:]
        let values = reachable(root)
        try work.add(values: values.reduce(0) { $0 + Self.size(nodes[$1].kind) })
        for index in values {
            if case .parameter(0, let position) = nodes[index].kind, position >= 0, position < arguments.count {
                replacement[index] = arguments[position]
            } else if Self.children(nodes[index].kind).contains(where: { replacement[$0] != nil }) {
                replacement[index] = add(Self.map(nodes[index].kind) { replacement[$0] ?? $0 })
            }
        }
        return replacement[root] ?? root
    }
}
