import Foundation

/// The operators of §8.4 and the identifiers.
extension SMProgram {
    // MARK: Program

    mutating func run(_ graph: inout SMGraph, _ work: inout SMWork) throws {
        while position < tokens.count {
            let before = stack.count, held = graph.held
            if case .reference(let number) = tokens[position] {
                position += 1
                let reference = references[number]
                if let failure = reference.failure { throw SMDeclined(failure) }
                guard let item = reference.item else { throw Self.malformed }
                try push(item, substitute: reference.substitutes)
            } else {
                try step(&graph, &work)
            }
            try work.add(max(1, stack.count - before))
            try work.add(values: graph.held - held)
            try graph.requireRoom()
        }
    }

    mutating func step(_ graph: inout SMGraph, _ work: inout SMWork) throws {
        if Self.isDigit(peek) { try identifier(&graph, &work); return }
        let first = try take()
        func unsupported(_ text: [UInt8]) -> SMDeclined {
            SMDeclined("unsupportedOperator:" + String(decoding: text, as: UTF8.self))
        }
        var popped: [SMItem] = []
        switch Character(UnicodeScalar(first)) {
        case "L":
            guard take("L") else { throw unsupported([first]) }
            let discriminator = try pop { $0.cls == .identifier }
            let name = try pop { $0.cls == .identifier }
            droppedDiscriminators[name.node] = discriminator.node
            try push(.privateName, name.node, [discriminator, name])
        case "s": try push(.module, swift(&graph), [])
        case "S": try standard(&graph)
        case "A": try substitution()
        case "C", "O", "V", "a":
            let name = try popName()
            popped = [name]
            let parent = try popContext(&graph, &popped)
            guard case .word(let text, let length) = graph[name.node].kind else { throw Self.malformed }
            let node = graph.add(.nominal(parent: parent, name: text, length: length, arguments: [], bound: false))
            if name.cls == .privateName { discriminators[node] = droppedDiscriminators[name.node] }
            try push(.nominal, node, popped, substitute: true)
        case "P":
            let name = try popName()
            popped = [name]
            let parent = try popContext(&graph, &popped)
            guard case .word(let text, let length) = graph[name.node].kind else { throw Self.malformed }
            try push(.protocolItem, graph.add(.protocolType(parent: parent, name: text, length: length)), popped, substitute: true)
        case "E":
            let module = try pop { $0.cls == .identifier || $0.cls == .module }
            let type = try pop { $0.cls == .nominal }
            guard !graph[type.node].bound else { throw Self.malformed }
            try push(.extensionContext, graph.add(.extensionContext(module: module.node, type: type.node)), [module, type])
        case "G":
            retroactives(&popped)
            let lists = try argumentLists(&popped)
            let type = try pop { $0.cls == .nominal }
            popped.append(type)
            guard !graph[type.node].bound else { throw Self.malformed }
            try push(.nominal, try apply(lists, to: type.node, &graph), popped, substitute: true)
        case "x": try push(.type, graph.add(.parameter(depth: 0, index: 0)), [])
        case "q": try push(.type, parameter(&graph), [])
        case "Q": try qualified(&graph)
        case "t":
            var elements: [(label: Int?, type: Int, variadic: Bool)] = []
            if let empty = pop(if: .emptyList) {
                popped = [empty]
            } else {
                while true {
                    let isFirst = pop(if: .separator)
                    let variadic = pop(if: .variadic)
                    var label: SMItem?
                    if stack.last?.cls == .identifier { label = stack.removeLast() }
                    let type = try popType()
                    popped += [isFirst, variadic, label, type].compactMap { $0 }
                    elements.append((label?.node, type.node, variadic != nil))
                    if isFirst != nil { break }
                }
            }
            try push(.type, graph.add(.tuple(elements.reversed())), popped)
        case "$":
            let negative = take("n")
            let value = try index()
            try push(.type, graph.add(.integer(negative ? -value : value)), [])
        case "B": try builtin(&graph)
        case "p":
            let protocols = try protocolList(&popped, &graph)
            try push(.type, graph.add(.existential(protocols: protocols, anyObject: false, superclass: nil)), popped)
        case "X": try extended(&graph, &work)
        case "m":
            let type = try popType()
            try push(.type, graph.add(.metatype(type.node)), [type])
        case "R": try requirement(&graph)
        case "Y": try attribute(&graph)
        case "K": try mark(.throwing, &graph)
        case "c": try function(&graph, prefix: "")
        case "z", "h", "n": try modifier(&graph, first == 122 ? "inout" : first == 104 ? "__shared" : "__owned")
        case "y": try mark(.emptyList, &graph)
        case "_": try mark(.separator, &graph)
        case "d": try mark(.variadic, &graph)
        case "H": try conformance(&graph)
        case "g":
            _ = try index()
            let item = try pop { $0.cls == .conformance || $0.cls == .dependentConformance }
            try push(.retroactive, item.node, [item])
        default: throw unsupported([first])
        }
    }

    /// The second character of a two-character operator.
    mutating func second() throws -> Character { Character(UnicodeScalar(try take())) }
    func unsupported(_ first: Character, _ next: Character) -> SMDeclined {
        SMDeclined("unsupportedOperator:\(first)\(next)")
    }

    mutating func modifier(_ graph: inout SMGraph, _ word: String) throws {
        let type = try popType()
        try push(.type, graph.add(.modifier(word, type.node)), [type])
    }

    mutating func standard(_ graph: inout SMGraph) throws {
        var next = peek
        var copies = 1
        if next == UInt8(ascii: "o") { position += 1; try push(.module, graph.word("__C"), []); return }
        if next == UInt8(ascii: "C") { position += 1; try push(.module, graph.word("__C_Synthesized"), []); return }
        if next == UInt8(ascii: "g") {
            position += 1
            let type = try popType()
            let node = graph.add(.nominal(parent: swift(&graph), name: "Optional", length: 8, arguments: [type.node], bound: true))
            try push(.nominal, node, [type], substitute: true)
            return
        }
        if Self.isDigit(next) {
            let count = try number()
            guard count <= 2_048 else { throw Self.malformed }
            copies = max(1, count)
            next = peek
        }
        var letter = String(UnicodeScalar(try take()))
        if letter == "c" { letter += String(UnicodeScalar(try take())) }
        let item: SMItem
        let swift = swift(&graph)
        if let name = SMStandardNames.types[letter] {
            item = .init(cls: .nominal, node: graph.add(.nominal(parent: swift, name: name, length: name.utf8.count,
                                                                arguments: [], bound: false)), depth: 1)
        } else if let name = SMStandardNames.protocols[letter] {
            item = .init(cls: .protocolItem,
                         node: graph.add(.protocolType(parent: swift, name: name, length: name.utf8.count)), depth: 1)
        } else {
            throw Self.malformed
        }
        for _ in 0..<copies { try push(item) }
    }

    mutating func substitution() throws {
        while true {
            var count: Int?
            if Self.isDigit(peek) { count = try number() }
            let next = try take()
            let entry: Int
            var repeats = 1
            var last = true
            if Self.isLower(next) || Self.isUpper(next) {
                entry = Int(next) - (Self.isLower(next) ? 97 : 65)
                if let count {
                    guard count <= 2_048 else { throw Self.malformed }
                    repeats = max(1, count)
                }
                last = Self.isUpper(next)
            } else if next == UInt8(ascii: "_") {
                entry = count.map { $0 + 27 } ?? 26
            } else {
                throw Self.malformed
            }
            guard entry < substitutions.count else { throw Self.malformed }
            for _ in 0..<repeats { try push(substitutions[entry]) }
            if last { return }
        }
    }

    mutating func parameter(_ graph: inout SMGraph) throws -> Int {
        /// A depth or index, unlike the number that writes it, stays below 2^31.
        func bounded(_ value: Int) throws -> Int {
            guard value <= Int(Int32.max) else { throw Self.malformed }
            return value
        }
        if take("z") { return graph.add(.parameter(depth: 0, index: 0)) }
        if take("s") { return graph.add(.selfParameter) }
        if take("d") {
            let depth = try bounded(try index() + 1)
            let position = try bounded(try index())
            return graph.add(.parameter(depth: depth, index: position))
        }
        return graph.add(.parameter(depth: 0, index: try bounded(try index() + 1)))
    }

    /// A protocol item when there is one on top, then an identifier.
    mutating func popMember(_ popped: inout [SMItem]) throws -> (protocolType: Int?, name: Int) {
        var protocolType: Int?
        if stack.last?.cls == .protocolItem { let item = stack.removeLast(); popped.append(item); protocolType = item.node }
        let name = try pop { $0.cls == .identifier }
        popped.append(name)
        return (protocolType, name.node)
    }

    mutating func qualified(_ graph: inout SMGraph) throws {
        let next = try second()
        var popped: [SMItem] = []
        switch next {
        case "z", "y", "x":
            let base = next == "z" ? graph.add(.parameter(depth: 0, index: 0)) : next == "y" ? try parameter(&graph) : -1
            let member = try popMember(&popped)
            var owner = base
            if next == "x" { let type = try popType(); popped.append(type); owner = type.node }
            try push(.type, graph.add(.member(base: owner, protocolType: member.protocolType, name: member.name)),
                     popped, substitute: true)
        case "Z", "Y", "X":
            let base = next == "Z" ? graph.add(.parameter(depth: 0, index: 0)) : next == "Y" ? try parameter(&graph) : -1
            var members: [(protocolType: Int?, name: Int)] = []
            try list(allowEmpty: false) { program in members.append(try program.popMember(&popped)) }
            var owner = base
            if next == "X" { let type = try popType(); popped.append(type); owner = type.node }
            for member in members.reversed() {
                owner = graph.add(.member(base: owner, protocolType: member.protocolType, name: member.name))
            }
            try push(.type, owner, popped, substitute: true)
        case "P":
            let types = try typeList(&popped)
            try push(.type, graph.add(.pack(types)), popped)
        case "p":
            let count = try popType()
            let pattern = try popType()
            try push(.type, graph.add(.expansion(pattern.node)), [count, pattern])
        case "o":
            let number = try index()
            retroactives(&popped)
            let lists = try argumentLists(&popped)
            let opaque = try pop { $0.cls == .opaque }
            popped.append(opaque)
            let arguments = lists.reversed().flatMap { $0 }
            try push(.type, graph.add(.opaqueResult(opaque: opaque.node, index: number, arguments: arguments)),
                     popped, substitute: true)
        default: throw unsupported("Q", next)
        }
    }

    mutating func builtin(_ graph: inout SMGraph) throws {
        let next = try second()
        if let name = SMStandardNames.builtins[String(next)] { try push(.type, graph.add(.builtin(name)), []); return }
        func size() throws -> Int {
            let value = try number()
            guard value >= 1, value <= 4_096, take("_") else { throw Self.malformed }
            return value
        }
        switch next {
        case "f": try push(.type, graph.add(.builtin("FPIEEE\(size())")), [])
        case "i": try push(.type, graph.add(.builtin("Int\(size())")), [])
        case "v":
            let count = try size()
            let element = try pop { item in
                switch graph[item.node].kind {
                case .builtin, .builtinVector: item.isType
                default: false
                }
            }
            try push(.type, graph.add(.builtinVector(count: count, element: element.node)), [element])
        case "V":
            let element = try popType()
            let count = try popType()
            try push(.type, graph.add(.builtinArray(count: count.node, element: element.node)), [element, count])
        default: throw unsupported("B", next)
        }
    }

    mutating func extended(_ graph: inout SMGraph, _ work: inout SMWork) throws {
        let next = try second()
        var popped: [SMItem] = []
        switch next {
        case "l":
            let protocols = try protocolList(&popped, &graph)
            try push(.type, graph.add(.existential(protocols: protocols, anyObject: true, superclass: nil)), popped)
        case "c":
            let superclass = try popType()
            popped = [superclass]
            let protocols = try protocolList(&popped, &graph)
            guard !protocols.isEmpty else { throw Self.malformed }
            try push(.type, graph.add(.existential(protocols: protocols, anyObject: false, superclass: superclass.node)), popped)
        case "P":
            let requirements = try requirementList(&popped)
            let base = try popType()
            popped.append(base)
            try push(.type, graph.add(.constrained(base: base.node, requirements: requirements)), popped)
        case "j":
            retroactives(&popped)
            var arguments: [Int] = []
            while stack.last?.isType == true { let item = stack.removeLast(); popped.append(item); arguments.append(item.node) }
            arguments.reverse()
            guard let shape = stack.popLast(), case .shape(let parameters) = shape.cls else { throw Self.malformed }
            guard arguments.count == parameters else { throw SMDeclined("existentialShape") }
            let value = try graph.substituting(shape.node, arguments, &work)
            let total = shape.depth + (popped.isEmpty ? 0 : popped.reduce(0) { max($0, $1.depth) })
            try push(SMItem(cls: .type, node: value, depth: total))
        case "p":
            let type = try popType()
            try push(.type, graph.add(.existentialMetatype(type.node)), [type])
        case "E": try function(&graph, prefix: "")
        case "B": try function(&graph, prefix: "@convention(block) ")
        case "L": try function(&graph, prefix: "@escaping @convention(block) ")
        case "C": try function(&graph, prefix: "@convention(c) ")
        case "K", "A": try function(&graph, prefix: "@autoclosure ")
        case "o": try modifier(&graph, "unowned")
        case "u": try modifier(&graph, "unowned(unsafe)")
        case "w": try modifier(&graph, "weak")
        default: throw unsupported("X", next)
        }
    }

    mutating func attribute(_ graph: inout SMGraph) throws {
        let next = try second()
        switch next {
        case "a": try mark(.async, &graph)
        case "b": try mark(.sendable, &graph)
        case "A": try mark(.isolatedAny, &graph)
        case "C": try mark(.nonsending, &graph)
        case "T": try mark(.sending, &graph)
        case "K", "c":
            let type = try popType()
            try mark(next == "K" ? .typedThrows : .globalActor, &graph, node: type.node, popped: [type])
        case "i": try modifier(&graph, "isolated")
        case "u": try modifier(&graph, "sending")
        default: throw unsupported("Y", next)
        }
    }

    mutating func function(_ graph: inout SMGraph, prefix: String) throws {
        var popped: [SMItem] = []
        func optional(_ mark: SMItem.Mark) -> SMItem? {
            let item = pop(if: mark)
            if let item { popped.append(item) }
            return item
        }
        let sending = optional(.sending) != nil
        var isolation = ""
        var actor: Int?
        if optional(.isolatedAny) != nil { isolation = "@isolated(any) " }
        else if optional(.nonsending) != nil { isolation = "nonisolated(nonsending) " }
        else if let item = optional(.globalActor) { actor = item.node }
        var thrown: Int?
        var throwing = optional(.throwing) != nil
        if !throwing, let item = optional(.typedThrows) { thrown = item.node; throwing = true }
        let sendable = optional(.sendable) != nil
        let isAsync = optional(.async) != nil
        func side() throws -> Int? {
            let item = try pop()
            popped.append(item)
            if item.cls == .mark(.emptyList) { return nil }
            guard item.isType else { throw Self.malformed }
            return item.node
        }
        let parameters = try side()
        let result = try side()
        try push(.type, graph.add(.function(prefix: prefix, isolation: isolation, actor: actor, sendable: sendable,
                                            parameters: parameters, isAsync: isAsync, throwing: throwing,
                                            thrown: thrown, sending: sending, result: result)), popped)
    }

    mutating func requirement(_ graph: inout SMGraph) throws {
        let next = try second()
        var popped: [SMItem] = []
        func same(_ subject: Int, _ type: SMItem, _ graph: inout SMGraph) throws {
            popped.append(type)
            try push(.requirement, graph.add(.sameType(subject: subject, type: type.node)), popped)
        }
        switch next {
        case "s":
            let subject = try parameter(&graph)
            try same(subject, try popType(), &graph)
        case "S":
            let subject = try popType()
            popped = [subject]
            try same(subject.node, try popType(), &graph)
        case "t", "T":
            let base = try parameter(&graph)
            var members: [(protocolType: Int?, name: Int)] = []
            if next == "t" {
                members = [try popMember(&popped)]
            } else {
                try list(allowEmpty: false) { program in members.append(try program.popMember(&popped)) }
            }
            var subject = base
            let memberDepth = depth(popped)
            for member in members.reversed() {
                subject = graph.add(.member(base: subject, protocolType: member.protocolType, name: member.name))
            }
            substitutions.append(.init(cls: .type, node: subject, depth: memberDepth))
            try same(subject, try popType(), &graph)
        case "i":
            let which = try index()
            let subject = try parameter(&graph)
            guard which <= 1 else { throw SMDeclined("invertedProtocols") }
            try push(.requirement, graph.add(.inverse(subject: subject, escapable: which == 1)), [])
        default: throw unsupported("R", next)
        }
    }

    mutating func conformance(_ graph: inout SMGraph) throws {
        let next = try second()
        var popped: [SMItem] = []
        func anyConformances() throws {
            _ = try popList(&popped) { program, found in
                let item = try program.pop { $0.cls == .conformance || $0.cls == .dependentConformance }
                found.append(item); return item.node
            }
        }
        func dependent() throws {
            let item = try pop { $0.cls == .dependentConformance }
            popped.append(item)
        }
        func done(_ cls: SMItem.Class, _ graph: inout SMGraph) throws { try push(cls, graph.add(.dropped), popped) }
        switch next {
        case "P", "p":
            _ = try popProtocol(&graph, &popped)
            try done(.conformanceRef, &graph)
        case "C":
            try anyConformances()
            let head = try pop()
            popped.append(head)
            if head.cls == .identifier || head.cls == .module {
                _ = try popProtocol(&graph, &popped)
            } else if head.cls != .conformanceRef {
                throw Self.malformed
            }
            popped.append(try popType())
            try done(.conformance, &graph)
        case "X":
            try anyConformances()
            try done(.conformance, &graph)
        case "D", "I", "A":
            let number = try index()
            _ = try popProtocol(&graph, &popped)
            if next == "D" { popped.append(try popType()) }
            if next == "I" { try dependent() }
            if next == "A" { popped.append(try popType()); try dependent() }
            guard number != 0 else { throw Self.malformed }
            try done(.dependentConformance, &graph)
        case "O":
            popped.append(try popType())
            try dependent()
            try done(.conformance, &graph)
        default: throw unsupported("H", next)
        }
    }

    /// Every class, struct, enum and type alias of the chain takes one list, innermost first.
    func apply(_ lists: [[Int]], to type: Int, _ graph: inout SMGraph) throws -> Int {
        if case .symbolNamed(let text, _) = graph[type].kind {
            return graph.add(.symbolNamed(text, arguments: lists.reversed().flatMap { $0 }))
        }
        var chain: [Int] = []
        var current = type
        walk: while true {
            switch graph[current].kind {
            case .nominal(let parent, _, _, _, _): chain.append(current); current = parent
            case .protocolType(let parent, _, _): chain.append(current); current = parent
            case .extensionContext(_, let extended): chain.append(current); current = extended
            default: break walk
            }
        }
        var taken: [Int] = []
        var next = 0
        for node in chain {
            if case .nominal = graph[node].kind, next < lists.count { taken.append(next); next += 1 }
            else { taken.append(-1) }
        }
        guard next == lists.count else { throw SMDeclined("genericArguments") }
        var parent = current
        for (position, node) in chain.enumerated().reversed() {
            switch graph[node].kind {
            case .nominal(_, let name, let length, _, _):
                let arguments = taken[position] >= 0 ? lists[taken[position]] : []
                parent = graph.add(.nominal(parent: parent, name: name, length: length, arguments: arguments, bound: true))
            case .protocolType(_, let name, let length):
                parent = graph.add(.protocolType(parent: parent, name: name, length: length))
            case .extensionContext(let module, _):
                parent = graph.add(.extensionContext(module: module, type: parent))
            default: break
            }
        }
        return parent
    }

    // MARK: Identifiers

    mutating func identifier(_ graph: inout SMGraph, _ work: inout SMWork) throws {
        var text: [UInt8] = []
        var length = 0
        func append(_ bytes: [UInt8]) throws {
            // Repeated words can grow without bound; only the length of an oversize name matters.
            length = min(length + bytes.count, 1 << 40)
            if length <= SMGraph.textLimit { text += bytes; try work.add(text: bytes.count) }
            else { try work.add(1) }
        }
        if take("0") {
            if take("0") {
                let count = try number()
                _ = take("_")
                let decoded = try SMPunycode.decode(try run(count, &work), &work)
                try append(Array(decoded.utf8))
            } else {
                var substituting = true
                while true {
                    while substituting, let next = peek, Self.isLower(next) || Self.isUpper(next) {
                        position += 1
                        let number = Int(next) - (Self.isLower(next) ? 97 : 65)
                        guard number < words.count else { throw Self.malformed }
                        if length <= SMGraph.textLimit { try append(Array(words[number].utf8)) }
                        else { length = min(length + words[number].utf8.count, 1 << 40); try work.add(1) }
                        if Self.isUpper(next) { substituting = false }
                    }
                    if take("0") { break }
                    let bytes = try run(try number(), &work)
                    learn(bytes)
                    try append(bytes)
                    if !substituting { break }
                }
            }
        } else {
            let bytes = try run(try number(), &work)
            learn(bytes)
            try append(bytes)
        }
        guard length > 0 else { throw Self.malformed }
        try push(.identifier, graph.add(.word(String(decoding: text, as: UTF8.self), length: length)), [], substitute: true)
    }

    mutating func run(_ count: Int, _ work: inout SMWork) throws -> [UInt8] {
        guard count > 0, count <= tokens.count - position else { throw Self.malformed }
        var bytes: [UInt8] = []
        bytes.reserveCapacity(count)
        for _ in 0..<count { bytes.append(try take()) }
        try work.add(count)
        return bytes
    }

    mutating func learn(_ run: [UInt8]) {
        var start: Int?
        for index in 0...run.count where words.count < 26 {
            let byte: UInt8 = index < run.count ? run[index] : 0
            if let from = start,
               byte == 95 || byte == 0 || (!Self.isUpper(run[index - 1]) && Self.isUpper(byte)) {
                if index - from >= 2 { words.append(String(decoding: run[from..<index], as: UTF8.self)) }
                start = nil
            }
            if start == nil, index < run.count, !Self.isDigit(byte), byte != 95 { start = index }
        }
    }
}
