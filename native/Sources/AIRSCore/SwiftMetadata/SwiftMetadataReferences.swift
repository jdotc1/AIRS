import Foundation

struct SMImported {
    let suffix: String
    let node: Int
    let module: String?
}

/// Where a context is used decides which kinds it may have.
enum SMPosition { case mangled, protocolOnly, typeDescriptor, any }

struct SMResolved {
    var record = SwiftMetadataReference()
    var item: SMItem?
}

/// A scanned and evaluated mangled name.
struct SMName {
    var mangled: String?
    var references: [SwiftMetadataReference] = []
    var text: String?
    var declined: String?
    /// The one item the program left.
    var item: SMItem?
    /// Where the values of this name alone begin in the graph.
    var mark = 0
}

extension SMResolver {
    // MARK: Imported names

    mutating func imported(_ symbol: String) throws -> SMImported {
        // Keyed by bytes: two symbols that are only canonically equivalent are not the same.
        let bytes = Array(symbol.utf8)
        if let cached = imports[bytes] { return try cached.get() }
        do {
            let found = try readImported(symbol, bytes)
            imports[bytes] = .success(found)
            return found
        } catch let declined as SMDeclined {
            imports[bytes] = .failure(declined)
            throw declined
        }
    }

    private mutating func readImported(_ symbol: String, _ bytes: [UInt8]) throws -> SMImported {
        try work.add(bytes.count)
        let suffixes = ["MXM", "MXE", "MXX", "Mn", "Mp", "MQ"]
        guard bytes.starts(with: Array("$s".utf8)),
              let suffix = suffixes.first(where: { bytes.count >= 2 + $0.utf8.count && bytes.suffix($0.utf8.count).elementsEqual($0.utf8) })
        else { throw SMDeclined("importedSymbolKind") }
        if suffix == "MQ" { return .init(suffix: suffix, node: graph.add(.opaque(parent: nil, symbol: symbol)), module: nil) }
        let entity = bytes[2..<(bytes.count - suffix.utf8.count)]
        if suffix != "MXE", suffix != "MXX", entity.allSatisfy({ $0 >= 0x21 && $0 <= 0x7e }) {
            let mark = graph.count
            if let found = try entityNode(Array(entity), suffix: suffix) {
                let node = graph.compact(from: mark, keeping: found)
                return .init(suffix: suffix, node: node, module: module(of: node))
            }
            graph.truncate(to: mark)
        }
        return .init(suffix: suffix, node: graph.add(.symbolNamed("«\(symbol)»", arguments: [])), module: nil)
    }

    private mutating func entityNode(_ entity: [UInt8], suffix: String) throws -> Int? {
        var program = SMProgram(tokens: entity.map(SMToken.character))
        do {
            try program.run(&graph, &work)
        } catch is SMDeclined {
            return nil
        }
        let stack = program.stack
        if suffix == "MXM" {
            return stack.count == 1 && stack[0].cls == .identifier ? stack[0].node : nil
        }
        if suffix == "Mn" {
            guard stack.count == 1, stack[0].cls == .nominal, !graph[stack[0].node].bound else { return nil }
            return stack[0].node
        }
        // One item is a standard protocol, `SH` or `ScA`; an entity never has a `P`.
        if stack.count == 1, stack[0].cls == .protocolItem, entity.first == UInt8(ascii: "S"),
           entity.count == (entity.dropFirst().first == UInt8(ascii: "c") ? 3 : 2) { return stack[0].node }
        guard stack.count == 2, stack[1].cls == .identifier,
              stack[0].cls == .identifier || stack[0].cls == .module || stack[0].cls == .extensionContext
              || (stack[0].cls == .nominal && !graph[stack[0].node].bound),
              case .word(let name, let length) = graph[stack[1].node].kind else { return nil }
        return graph.add(.protocolType(parent: stack[0].node, name: name, length: length))
    }

    /// The module that declares the innermost extension of the chain, else the outermost context.
    private func module(of node: Int) -> String? {
        var current = node
        while true {
            switch graph[current].kind {
            case .nominal(let parent, _, _, _, _): current = parent
            case .protocolType(let parent, _, _): current = parent
            case .extensionContext(let module, _): current = module
            case .word(let name, _): return name
            default: return nil
            }
        }
    }

    // MARK: Reference records

    mutating func reference(_ target: SMSlotTarget, form: String, position: SMPosition, level: Int) throws -> SMResolved {
        var result = SMResolved()
        result.record.form = form
        switch target {
        case .symbol(let symbol):
            result.record.symbol = symbol
            do {
                let found = try imported(symbol)
                let kinds = ["Mn": "nominal", "Mp": "protocol", "MQ": "opaqueType", "MXM": "module",
                             "MXE": "extension", "MXX": "anonymous"]
                result.record.kind = kinds[found.suffix]
                let allowed: [String] = switch position {
                case .mangled: ["Mn", "Mp", "MQ"]
                case .protocolOnly: ["Mp"]
                case .typeDescriptor: ["Mn"]
                case .any: Array(kinds.keys)
                }
                guard allowed.contains(found.suffix) else { throw SMDeclined("importedSymbolKind") }
                result.record.name = try graph.text(found.node, &work)
                let cls: SMItem.Class = found.suffix == "Mp" ? .protocolItem : found.suffix == "MQ" ? .opaque : .nominal
                result.item = SMItem(cls: cls, node: found.node, depth: 1)
            } catch let declined as SMDeclined {
                result.record.declined = declined.reason
            }
        case .local(let address):
            if address % 4 == 0 && image.isMapped(address, 8) {
                let kind = Int(try image.word(address) & 0x1f)
                result.record.kind = Self.kindNames[kind]
                result.record.address = address
            }
            do {
                let found = try context(address, level: level)
                let allowed: [Int] = switch position {
                case .mangled: [3, 4, 16, 17, 18]
                case .protocolOnly: [3]
                case .typeDescriptor: [16, 17, 18]
                case .any: Array(Self.kindNames.keys)
                }
                guard allowed.contains(found.kind) else { throw SMDeclined("contextKind:\(found.kind)") }
                result.record.name = try graph.text(found.node, &work)
                let cls: SMItem.Class = found.kind == 3 ? .protocolItem : found.kind == 4 ? .opaque : .nominal
                result.item = SMItem(cls: cls, node: found.node, depth: 1)
            } catch let declined as SMDeclined {
                result.record.declined = declined.reason
            }
        }
        return result
    }

    /// A symbolic reference inside a mangled name; its word stands at `at`.
    private mutating func symbolic(_ control: UInt8, at: UInt64, level: Int) throws -> (SwiftMetadataReference, SMReferenceItem) {
        var record = SwiftMetadataReference()
        var item: SMItem?
        var substitutes = false
        var failure: String?
        do {
            let word = Int32(bitPattern: try image.word(at))
            guard word != 0 else { throw SMDeclined("nullReference") }
            switch control {
            case 0x01, 0x02:
                record.form = control == 1 ? "direct" : "indirect"
                var target = SMSlotTarget.local(try SMImage.add(at, Int(word)))
                if control == 2, case .local(let slot) = target { target = try resolve(slot) }
                let resolved = try reference(target, form: control == 1 ? "direct" : "indirect",
                                             position: .mangled, level: level)
                record = resolved.record
                item = resolved.item
                substitutes = item?.cls != .opaque
            case 0x09:
                record.form = "direct"
                record.kind = "accessor"
                let target = try SMImage.add(at, Int(word))
                guard image.isMapped(target, 1) else { throw SMDeclined("unmappedAddress") }
                record.address = target
                failure = "accessorReference"
            case 0x0a, 0x0b:
                record.form = "direct"
                record.kind = "existentialShape"
                let target = try SMImage.add(at, Int(word))
                if target % 4 == 0 && image.isMapped(target, 12) { record.address = target }
                guard control == 0x0b else { throw SMDeclined("existentialShape") }
                let (name, shape) = try shape(target)
                record.name = name
                item = shape
            case 0x0c:
                record.form = "direct"
                record.kind = "objcProtocol"
                let target = try SMImage.add(at, Int(word))
                if target % 4 == 0 && image.isMapped(target, 8) { record.address = target }
                let node = try objcProtocol(target)
                record.name = try graph.text(node, &work)
                item = SMItem(cls: .protocolItem, node: node, depth: 1)
                substitutes = true
            default:
                throw SMDeclined("symbolicReference:\(control)")
            }
        } catch let declined as SMDeclined {
            record.declined = declined.reason
        }
        if let declined = record.declined { failure = "reference:" + declined; item = nil }
        return (record, .init(item: item, failure: failure, substitutes: substitutes))
    }

    /// The single item of a name without symbolic references, or nil.
    private mutating func plainValue(_ address: UInt64) throws -> SMItem? {
        let scanned: SMScan
        do { scanned = try scan(address) } catch is SMDeclined { return nil }
        guard scanned.references.isEmpty else { return nil }
        var program = SMProgram(tokens: scanned.grammar)
        do { try program.run(&graph, &work) } catch is SMDeclined { return nil }
        return program.stack.count == 1 ? program.stack[0] : nil
    }

    /// Of the values that `make` adds, only those of its result are kept. A name can hold many references.
    private mutating func keepingResult(_ make: (inout Self) throws -> Int) throws -> Int {
        let mark = graph.count
        do { return graph.compact(from: mark, keeping: try make(&self)) } catch {
            graph.truncate(to: mark)
            throw error
        }
    }

    mutating func objcProtocol(_ address: UInt64) throws -> Int {
        try image.requireRecord(address, 8)
        return try keepingResult { resolver in
            guard let name = try resolver.direct(address + 4), let value = try resolver.plainValue(name),
                  case .existential(let protocols, false, nil) = resolver.graph[value.node].kind, protocols.count == 1
            else { throw SMDeclined("objcProtocolReference") }
            return protocols[0]
        }
    }

    private mutating func shape(_ address: UInt64) throws -> (String, SMItem) {
        let bad = SMDeclined("existentialShape")
        try image.requireRecord(address, 12)
        let flags = try image.word(address + 4)
        let generalized = flags & 0x100 != 0
        guard image.isMapped(address, generalized ? 28 : 20) else { throw SMDeclined("unmappedAddress") }
        guard flags & 0xff <= 2, flags & ~UInt32(0x1bff) == 0 else { throw bad }
        let parameters = generalized ? Int(try image.half(address + 20)) : 0
        var text = "", depth = 0
        let node = try keepingResult { resolver in
            guard let name = try resolver.direct(address + 8), let value = try resolver.plainValue(name), value.isType
            else { throw bad }
            let graph = resolver.graph
            var existential = value.node
            if case .existentialMetatype(let inner) = graph[existential].kind { existential = inner }
            guard case .constrained = graph[existential].kind else { throw bad }
            for node in graph.reachable(value.node) {
                if case .parameter(let depth, let index) = graph[node].kind, depth != 0 || index >= parameters { throw bad }
            }
            text = try graph.text(value.node, &resolver.work)
            depth = value.depth
            return value.node
        }
        return (text, SMItem(cls: .shape(parameters: parameters), node: node, depth: depth))
    }

    // MARK: Names

    struct SMScan {
        var tokens: [SMToken] = []
        var mangled: [UInt8] = []
        var references: [(control: UInt8, address: UInt64)] = []
        /// A leading `$s` is kept in `mangled`; the grammar starts after it.
        var grammar: [SMToken] {
            tokens.starts(with: [.character(36), .character(115)]) ? Array(tokens.dropFirst(2)) : tokens
        }
    }

    mutating func scan(_ address: UInt64) throws -> SMScan {
        var result = SMScan()
        var at = address, consumed = 0
        // The bytes left in the segment that holds `at`. A name may go on in the next segment.
        var offset = 0, left = 0
        while true {
            if left == 0 {
                guard let region = image.region(at) else { throw SMDeclined("unmappedAddress") }
                (offset, left) = region
            }
            let byte = image.bytes[offset]
            let size = (0x01...0x17).contains(byte) ? 5 : 1
            try work.add(text: size)
            if byte == 0 { break }
            guard consumed + size <= 65_536 else { throw SMDeclined("mangledNameLimit") }
            switch byte {
            case 0x01...0x17:
                let word = try SMImage.add(at, 1)
                guard image.isMapped(word, 4) else { throw SMDeclined("unmappedAddress") }
                result.tokens.append(.reference(result.references.count))
                result.references.append((byte, word))
                result.mangled += Array("_____".utf8)
            case 0x18...0x1f: throw SMDeclined("absoluteSymbolicReference")
            case 0xff: break
            case 0x21...0x7e:
                result.tokens.append(.character(byte))
                result.mangled.append(byte)
            default: throw SMDeclined("invalidMangledByte")
            }
            consumed += size
            at = try SMImage.add(at, size)
            offset += size
            left = max(0, left - size)
        }
        return result
    }

    /// Scans, resolves and runs the name at `address`. With `keepValue` the values since `mark` stay in the graph
    /// when the name is read, and the caller drops them; otherwise only the class of `item` may be used.
    mutating func evaluate(_ address: UInt64, level: Int, keepValue: Bool = true) throws -> SMName {
        var name = SMName()
        let scanned: SMScan
        do { scanned = try scan(address) } catch let declined as SMDeclined {
            name.declined = declined.reason
            return name
        }
        name.mangled = scanned.mangled.isEmpty ? nil : String(decoding: scanned.mangled, as: UTF8.self)
        name.references = Array(repeating: .init(), count: scanned.references.count)
        var items = [SMReferenceItem](repeating: .init(), count: scanned.references.count)
        // Contexts are kept for other names, so they come first. All that follows them is this name's alone.
        for keptForOthers in [true, false] {
            name.mark = graph.count
            for (index, reference) in scanned.references.enumerated() where (reference.control <= 2) == keptForOthers {
                (name.references[index], items[index]) = try symbolic(reference.control, at: reference.address, level: level)
            }
        }
        do {
            var program = SMProgram(tokens: scanned.grammar, references: items)
            try program.run(&graph, &work)
            guard program.stack.count == 1, let item = program.stack.first,
                  item.isType || item.cls == .protocolItem else { throw SMProgram.malformed }
            name.item = item
            if keepValue { return name }
            name.text = try graph.text(item.node, &work)
        } catch let declined as SMDeclined {
            name.declined = declined.reason
        }
        graph.truncate(to: name.mark)
        return name
    }

    /// The typeRef of a mangled name; nil stands for the null pointer where a name is required.
    mutating func typeRef(_ address: UInt64?, allow: SMAllow = .type, level: Int = 0) throws -> SwiftMetadataTypeRef {
        guard let address else { return .init(declined: "nullReference") }
        let key = SMKey(address: address, level: level)
        let name: SMName
        if let cached = names[key] {
            name = cached
        } else {
            name = try evaluate(address, level: level, keepValue: false)
            names[key] = name
        }
        var result = SwiftMetadataTypeRef(mangled: name.mangled, references: name.references,
                                          text: name.text, declined: name.declined)
        if let item = name.item {
            let fits = switch allow {
            case .type: item.isType
            case .protocolOnly: item.cls == .protocolItem
            case .typeOrProtocol: true
            }
            if !fits { result.text = nil; result.declined = "malformedMangling" }
        }
        return result
    }
}

enum SMAllow { case type, protocolOnly, typeOrProtocol }
