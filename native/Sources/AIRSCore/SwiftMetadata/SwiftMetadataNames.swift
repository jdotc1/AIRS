import Foundation

enum SMToken: Equatable {
    case character(UInt8)
    /// Index into the resolved references of the name.
    case reference(Int)
}

struct SMItem {
    enum Mark { case emptyList, separator, variadic, async, sendable, throwing, isolatedAny, nonsending, sending
        case typedThrows, globalActor }
    enum Class: Equatable {
        case identifier, privateName, module, nominal, type, protocolItem, opaque, shape(parameters: Int)
        case extensionContext, requirement, conformance, dependentConformance, conformanceRef, retroactive
        case mark(Mark)
    }
    var cls: Class
    var node: Int
    var depth: Int
    var isType: Bool { cls == .nominal || cls == .type }
}

/// What a symbolic reference stands for inside the program.
struct SMReferenceItem {
    var item: SMItem?
    /// Why the program fails at this position.
    var failure: String?
    var substitutes = false
}

/// Scanned and produced work, for the guard of the contract against hostile input.
struct SMWork {
    private(set) var total = 0
    mutating func add(_ amount: Int) throws {
        total += min(amount, 1 << 31)
        if total > 1 << 30 { throw SwiftMetadataRefusal(code: "workLimit") }
    }
    /// Making or walking a value, or a part of one, takes as long as scanning many bytes.
    mutating func add(values: Int) throws { try add(values * 16) }
    /// Text is kept, so it costs more than the bytes that are only looked at.
    mutating func add(text: Int) throws { try add(min(text, 1 << 31) * 4) }
}

/// A mangled name as a program for a stack machine.
struct SMProgram {
    static let malformed = SMDeclined("malformedMangling")
    /// Every item but a mark adds to the text, so a name with more of them has none within its limit.
    static let stackLimit = 1 << 20
    let tokens: [SMToken]
    let references: [SMReferenceItem]
    var position = 0
    var stack: [SMItem] = []
    var substitutions: [SMItem] = []
    var words: [String] = []
    /// What `LL` dropped: by the name's node, and by the node of a nominal type so named.
    var droppedDiscriminators: [Int: Int] = [:]
    var discriminators: [Int: Int] = [:]
    private var swiftModule: Int?

    init(tokens: [SMToken], references: [SMReferenceItem] = []) {
        self.tokens = tokens
        self.references = references
    }

    // MARK: Reading

    var peek: UInt8? {
        if position < tokens.count, case .character(let value) = tokens[position] { return value }
        return nil
    }
    mutating func take() throws -> UInt8 {
        guard let value = peek else { throw Self.malformed }
        position += 1
        return value
    }
    mutating func take(_ wanted: Character) -> Bool {
        guard peek == wanted.asciiValue else { return false }
        position += 1
        return true
    }
    static func isDigit(_ byte: UInt8?) -> Bool { byte.map { $0 >= 48 && $0 <= 57 } ?? false }
    static func isLower(_ byte: UInt8) -> Bool { byte >= 97 && byte <= 122 }
    static func isUpper(_ byte: UInt8) -> Bool { byte >= 65 && byte <= 90 }

    mutating func number() throws -> Int {
        guard Self.isDigit(peek) else { throw Self.malformed }
        var value = 0
        while Self.isDigit(peek) {
            value = value * 10 + Int(try take() - 48)
            if value > Int(Int32.max) { throw Self.malformed }
        }
        return value
    }

    mutating func index() throws -> Int {
        if take("_") { return 0 }
        let value = try number()
        guard take("_") else { throw Self.malformed }
        return value + 1
    }

    // MARK: Items

    func depth(_ popped: [SMItem]) -> Int { popped.reduce(0) { max($0, $1.depth) } + 1 }

    mutating func push(_ cls: SMItem.Class, _ node: Int, _ popped: [SMItem], substitute: Bool = false) throws {
        try push(SMItem(cls: cls, node: node, depth: depth(popped)), substitute: substitute)
    }
    mutating func push(_ item: SMItem, substitute: Bool = false) throws {
        if item.depth > 512 { throw SMDeclined("depthLimit") }
        if stack.count >= Self.stackLimit { throw SwiftMetadataRefusal(code: "workLimit") }
        stack.append(item)
        if substitute { substitutions.append(item) }
    }
    mutating func mark(_ mark: SMItem.Mark, _ graph: inout SMGraph, node: Int? = nil, popped: [SMItem] = []) throws {
        try push(.mark(mark), node ?? graph.add(.dropped), popped)
    }
    /// One value for all uses of the module in this name.
    mutating func swift(_ graph: inout SMGraph) -> Int {
        let module = swiftModule ?? graph.word("Swift")
        swiftModule = module
        return module
    }
    mutating func pop() throws -> SMItem {
        guard let item = stack.popLast() else { throw Self.malformed }
        return item
    }
    mutating func pop(_ test: (SMItem) -> Bool) throws -> SMItem {
        let item = try pop()
        guard test(item) else { throw Self.malformed }
        return item
    }
    mutating func pop(if mark: SMItem.Mark) -> SMItem? {
        stack.last?.cls == .mark(mark) ? stack.popLast() : nil
    }
    mutating func popType() throws -> SMItem { try pop { $0.isType } }
    mutating func popName() throws -> SMItem { try pop { $0.cls == .identifier || $0.cls == .privateName } }
    mutating func popContext(_ graph: inout SMGraph, _ popped: inout [SMItem]) throws -> Int {
        let item = try pop()
        popped.append(item)
        switch item.cls {
        case .identifier, .module, .extensionContext: return item.node
        case .nominal where !graph[item.node].bound: return item.node
        default: throw Self.malformed
        }
    }
    /// A protocol item, or a name and then a context.
    mutating func popProtocol(_ graph: inout SMGraph, _ popped: inout [SMItem]) throws -> Int {
        let item = try pop()
        popped.append(item)
        if item.cls == .protocolItem { return item.node }
        guard item.cls == .identifier || item.cls == .privateName,
              case .word(let name, let length) = graph[item.node].kind else { throw Self.malformed }
        let parent = try popContext(&graph, &popped)
        return graph.add(.protocolType(parent: parent, name: name, length: length))
    }
    /// Elements up to and including the first in program order, which `_` follows; `y` is empty.
    mutating func list(allowEmpty: Bool, _ element: (inout SMProgram) throws -> Void) throws {
        if allowEmpty, pop(if: .emptyList) != nil { return }
        while true {
            let isFirst = pop(if: .separator) != nil
            try element(&self)
            if isFirst { return }
        }
    }
    mutating func popList(_ popped: inout [SMItem], allowEmpty: Bool = true,
                                  _ element: (inout SMProgram, inout [SMItem]) throws -> Int) throws -> [Int] {
        var result: [Int] = []
        var found: [SMItem] = []
        if allowEmpty, let empty = pop(if: .emptyList) { popped.append(empty); return [] }
        while true {
            let separator = pop(if: .separator)
            if let separator { found.append(separator) }
            result.append(try element(&self, &found))
            if separator != nil { break }
        }
        popped += found
        return result.reversed()
    }
    mutating func typeList(_ popped: inout [SMItem]) throws -> [Int] {
        try popList(&popped) { program, found in
            let item = try program.popType(); found.append(item); return item.node
        }
    }
    mutating func protocolList(_ popped: inout [SMItem], _ graph: inout SMGraph) throws -> [Int] {
        try popList(&popped) { program, found in try program.popProtocol(&graph, &found) }
    }
    mutating func requirementList(_ popped: inout [SMItem]) throws -> [Int] {
        try popList(&popped, allowEmpty: false) { program, found in
            let item = try program.pop { $0.cls == .requirement }; found.append(item); return item.node
        }
    }
    mutating func retroactives(_ popped: inout [SMItem]) {
        while stack.last?.cls == .retroactive { popped.append(stack.removeLast()) }
    }
    /// All types on top form a list, then `y` ends the lists or `_` starts the next. Innermost first.
    mutating func argumentLists(_ popped: inout [SMItem]) throws -> [[Int]] {
        var lists: [[Int]] = []
        while true {
            var types: [Int] = []
            while stack.last?.isType == true { let item = stack.removeLast(); popped.append(item); types.append(item.node) }
            lists.append(types.reversed())
            let mark = try pop()
            popped.append(mark)
            if mark.cls == .mark(.emptyList) { return lists }
            guard mark.cls == .mark(.separator) else { throw Self.malformed }
        }
    }
}
