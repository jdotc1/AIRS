import Foundation

/// A context with its full name.
struct SMContext {
    let node: Int
    let kind: Int
    let module: String?
    let isPrivate: Bool
    /// The walk ended at an imported symbol that is not a module.
    let endsOutside: Bool
    /// Local contexts of the walk, outermost first.
    let chain: [UInt64]
}

struct SMKey: Hashable { let address: UInt64; let level: Int }

/// What §6.3 states of a context that a walk has met.
struct SMContextPart {
    let kind: Int
    let flags: UInt32
    let name: String?
    let parent: SMSlotTarget?
    let extends: String?
    let protocolExtension: Bool
}

/// Everything that names and contexts need: the image, its pointers, the value graph and the caches.
struct SMResolver {
    static let kindNames = [0: "module", 1: "extension", 2: "anonymous", 3: "protocol", 4: "opaqueType",
                            16: "class", 17: "struct", 18: "enum"]
    static let fixedSizes = [0: 12, 1: 12, 2: 8, 3: 24, 4: 8, 16: 44, 17: 28, 18: 28]

    let image: SMImage
    var pointers: SMPointers
    var graph = SMGraph()
    var work = SMWork()
    var contexts: [SMKey: Result<SMContext, SMDeclined>] = [:]
    var parts: [UInt64: SMContextPart] = [:]
    var names: [SMKey: SMName] = [:]
    var imports: [[UInt8]: Result<SMImported, SMDeclined>] = [:]
    /// Parameters of each depth that a generic extension starts; nil when all are one depth.
    var extensionGroups: [UInt64: [Int]?] = [:]

    init(image: SMImage, pointerVersion: Int = 1) {
        self.image = image
        pointers = SMPointers(image, version: pointerVersion)
    }

    /// The target of an indirectable pointer field. `bits` is what the caller has taken out of the offset.
    mutating func indirectable(_ field: UInt64, _ value: Int32, mask: Int32 = 1) throws -> SMSlotTarget {
        if value == 0 { throw SMDeclined("nullReference") }
        let target = try SMImage.add(field, Int(value & ~mask))
        if value & 1 == 0 { return .local(target) }
        return try resolve(target)
    }

    mutating func resolve(_ slot: UInt64) throws -> SMSlotTarget { try pointers.resolve(slot, &work) }

    mutating func direct(_ field: UInt64) throws -> UInt64? {
        let value = Int32(bitPattern: try image.word(field))
        return value == 0 ? nil : try SMImage.add(field, Int(value))
    }

    mutating func requiredDirect(_ field: UInt64) throws -> UInt64 {
        guard let target = try direct(field) else { throw SMDeclined("nullReference") }
        return target
    }

    /// A C string, ended inside the mapped range it starts in.
    mutating func string(_ address: UInt64) throws -> String {
        guard let region = image.region(address) else { throw SMDeclined("unmappedAddress") }
        guard let text = try image.text(file: region.offset, room: region.available, &work) else { throw SMDeclined("invalidText") }
        return text
    }

    // MARK: Walks

    mutating func context(_ address: UInt64, level: Int) throws -> SMContext {
        let key = SMKey(address: address, level: level)
        if let cached = contexts[key] { return try cached.get() }
        do {
            let found = try walk(address, level: level)
            contexts[key] = .success(found)
            return found
        } catch let declined as SMDeclined {
            contexts[key] = .failure(declined)
            throw declined
        }
    }

    private struct Step {
        let address: UInt64
        let kind: Int
        var name = ""
        var extended: Int?
        var flags: UInt32 = 0
        var parent: SMSlotTarget?
    }

    private mutating func walk(_ start: UInt64, level: Int) throws -> SMContext {
        var address = start
        var steps: [Step] = []
        var outer: SMImported?
        while true {
            guard steps.count < 64 else { throw SMDeclined("contextChain") }
            try image.requireRecord(address, 8)
            let flags = try image.word(address)
            let kind = Int(flags & 0x1f)
            guard let size = Self.fixedSizes[kind] else { throw SMDeclined("contextKind:\(kind)") }
            guard flags & 0xff00 == 0, !((kind == 0 || kind == 3) && flags & 0xa0 != 0) else {
                throw SMDeclined("contextFlags")
            }
            guard image.isMapped(address, size) else { throw SMDeclined("unmappedAddress") }
            var step = Step(address: address, kind: kind)
            step.flags = flags
            if kind == 0 || kind == 3 || kind >= 16 {
                step.name = try contextName(address, kind: kind, flags: flags)
            }
            if kind == 1 {
                guard level < 4 else { throw SMDeclined("contextChain") }
                step.extended = try extendedType(address, flags: flags, level: level + 1)
            }
            let parent = Int32(bitPattern: try image.word(address + 4))
            guard (kind == 0) == (parent == 0) else { throw SMDeclined("contextChain") }
            if kind == 0 { steps.append(step); break }
            let target = try indirectable(address + 4, parent)
            step.parent = target
            steps.append(step)
            switch target {
            case .symbol(let symbol):
                let imported = try imported(symbol)
                if kind == 1 && imported.suffix != "MXM" { throw SMDeclined("contextChain") }
                outer = imported
            case .local(let next):
                if kind == 1 {
                    guard next % 4 == 0, image.isMapped(next, 8), try image.word(next) & 0x1f == 0 else {
                        throw SMDeclined("contextChain")
                    }
                }
                address = next
                continue
            }
            break
        }

        let mark = graph.count
        do {
            let found = try named(steps, outer: outer)
            try graph.requireRoom()
            for step in steps {
                var extends: String?
                if let extended = step.extended { extends = try graph.text(extended, &work) }
                let named = step.kind == 0 || step.kind == 3 || step.kind >= 16
                let fromConstraint = if case .some(.none) = extensionGroups[step.address] { true } else { false }
                parts[step.address] = SMContextPart(
                    kind: step.kind, flags: step.flags, name: named ? step.name : nil, parent: step.parent,
                    extends: extends, protocolExtension: step.kind == 1 && fromConstraint)
            }
            return found
        } catch {
            graph.truncate(to: mark)
            throw error
        }
    }

    /// The context of the first step, whose parents follow it. Every value it adds belongs to the result.
    private mutating func named(_ steps: [Step], outer: SMImported?) throws -> SMContext {
        var node = outer?.node
        var module = outer?.module
        var isPrivate = outer?.suffix == "MXX"
        for step in steps.reversed() {
            switch step.kind {
            case 0:
                node = graph.word(step.name)
                module = step.name
            case 1:
                guard let parent = node, let extended = step.extended else { throw SMDeclined("contextChain") }
                node = graph.add(.extensionContext(module: parent, type: extended))
            case 2:
                isPrivate = true
            case 3:
                guard let parent = node else { throw SMDeclined("contextChain") }
                node = graph.add(.protocolType(parent: parent, name: step.name, length: step.name.utf8.count))
            case 4:
                node = graph.add(.opaque(parent: node, symbol: ""))
            default:
                guard let parent = node else { throw SMDeclined("contextChain") }
                node = graph.add(.nominal(parent: parent, name: step.name, length: step.name.utf8.count,
                                          arguments: [], bound: false))
            }
        }
        guard let node, let first = steps.first else { throw SMDeclined("contextChain") }
        guard graph[node].length <= SMGraph.textLimit else { throw SMDeclined("textLimit") }
        return .init(node: node, kind: first.kind, module: module, isPrivate: isPrivate,
                     endsOutside: outer.map { $0.suffix != "MXM" } ?? false, chain: steps.reversed().map(\.address))
    }

    private mutating func contextName(_ address: UInt64, kind: Int, flags: UInt32) throws -> String {
        var at = try requiredDirect(address + 8)
        var name = try string(at)
        guard !name.isEmpty else { throw SMDeclined("emptyName") }
        // Kind-specific bit 2: the name is followed by tagged import information.
        guard kind >= 16, flags & (1 << 18) != 0 else { return name }
        var length = name.utf8.count
        var ownName: String?
        var related: String?
        var count = 0
        while true {
            at = try SMImage.add(at, length + 1)
            let item = try string(at)
            if item.isEmpty { break }
            count += 1
            guard count <= 16 else { throw SMDeclined("invalidText") }
            length = item.utf8.count
            guard let value = String(validating: item.utf8.dropFirst(), as: UTF8.self) else { throw SMDeclined("invalidText") }
            if item.utf8.first == UInt8(ascii: "N") { ownName = value }
            if item.utf8.first == UInt8(ascii: "R") { related = value }
        }
        name = ownName ?? name
        guard !name.isEmpty else { throw SMDeclined("emptyName") }
        if let related { name = "related decl '\(related)' for \(name)" }
        return name
    }

    // MARK: Extensions

    /// The node for `T` of `(extension in M):T`.
    private mutating func extendedType(_ address: UInt64, flags: UInt32, level: Int) throws -> Int {
        let refused = SMDeclined("extendedType")
        do {
            var layout: SMGenericLayout?
            if flags & 0x80 != 0 { layout = try genericLayout(address + 12) }
            let value = try evaluate(try requiredDirect(address + 8), level: level)
            guard value.declined == nil, let item = value.item else { throw refused }
            if case .parameter(0, 0) = graph[item.node].kind {
                // What follows is kept for other names.
                graph.truncate(to: value.mark)
                guard let layout else { throw refused }
                var found: [Int] = []
                for index in 0..<layout.requirementCount {
                    let at = layout.requirements + UInt64(index * 12)
                    let requirementFlags = try image.word(at)
                    guard requirementFlags & ~0x1bf == 0, requirementFlags & 0x1f == 0 else { continue }
                    guard let subject = try direct(at + 4), try image.byte(subject) == UInt8(ascii: "x"),
                          try image.byte(smStep(subject, 1)) == 0 else { continue }
                    let word = Int32(bitPattern: try image.word(at + 8))
                    guard word & 2 == 0 else { throw refused }
                    let target = try indirectable(at + 8, word, mask: 3)
                    let protocolReference = try reference(target, form: word & 1 == 0 ? "direct" : "indirect",
                                                          position: .protocolOnly, level: level)
                    guard let protocolItem = protocolReference.item else { throw refused }
                    found.append(protocolItem.node)
                }
                guard found.count == 1 else { throw refused }
                extensionGroups[address] = .some(nil)
                return found[0]
            }
            guard item.cls == .nominal else { graph.truncate(to: value.mark); throw refused }
            var groups: [Int] = []
            var current = item.node
            var chain: [Int] = []
            walk: while true {
                chain.append(current)
                switch graph[current].kind {
                case .nominal(let parent, _, _, let arguments, _):
                    if !arguments.isEmpty { groups.append(arguments.count) }
                    current = parent
                case .protocolType(let parent, _, _): current = parent
                case .extensionContext(_, let type): current = type
                case .symbolNamed(_, let arguments):
                    if !arguments.isEmpty { groups.append(arguments.count) }
                    break walk
                default: break walk
                }
            }
            extensionGroups[address] = .some(groups.reversed())
            // The full name carries no arguments: rebuild the chain without them.
            var replacement: [Int: Int] = [:]
            for node in chain.reversed() {
                let change = { (index: Int) in replacement[index] ?? index }
                switch graph[node].kind {
                case .nominal(let parent, let name, let length, _, _):
                    replacement[node] = graph.add(.nominal(parent: change(parent), name: name, length: length,
                                                           arguments: [], bound: false))
                case .symbolNamed(let text, _): replacement[node] = graph.add(.symbolNamed(text, arguments: []))
                case .protocolType, .extensionContext: replacement[node] = graph.add(SMGraph.map(graph[node].kind, change))
                default: break
                }
            }
            // The arguments are not needed any more.
            return graph.compact(from: value.mark, keeping: replacement[item.node] ?? item.node)
        } catch is SMDeclined {
            throw refused
        }
    }
}
