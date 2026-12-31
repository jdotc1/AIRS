import Foundation

/// Reads the view tree of an image from the `Body` types that its conformances record. Nothing is run.
public struct SwiftViewTreesReader: Sendable {
    /// §7: the most rows of one document.
    static let rowLimit = 1_000_000
    /// The most rows of the document that is read; smaller in tests.
    var rowLimit = SwiftViewTreesReader.rowLimit
    /// In tests, the work that is left for §8 of the budget it otherwise shares with the metadata.
    var codeWork: Int?
    /// §8.9 and §8.10 are not in the model yet: off, but in tests.
    var version2 = false
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice. Throws `SwiftMetadataRefusal`.
    public func read(_ image: [UInt8]) throws -> SwiftViewTrees {
        var read = try SwiftFunctionMapReader().readResolving(image)
        var walk = SwiftViewTreeWalk(read.metadata, read.functions, rowLimit: rowLimit)
        try walk.readBodies()
        var result = walk.result
        if let codeWork {
            read.resolver.work = SMWork()
            try read.resolver.work.add((1 << 30) - codeWork)
        }
        try SwiftViewTreeCode.append(to: &result, &read.resolver, rowLimit: rowLimit,
                                     sources: version2 ? read.metadata : nil)
        return result
    }
}

/// Why a body has no rows (§7).
private struct SwiftViewTreeRefusal: Error {
    let reason: String
}

/// A conformance of a view protocol that has a `Body`.
private struct SwiftViewTreeRoot {
    let record: UInt64
    let protocolName: String
    let isApp: Bool
    let descriptor: UInt64?
    let body: String?
    /// Why the root lists no content (§3).
    var edge: String?
}

private struct SwiftViewTreeWalk {
    /// The most leaves of one choice, or parts of one modifier: the text limit keeps every type far below it.
    private static let partLimit = SwiftViewTreesReader.rowLimit
    private let rowLimit: Int
    /// The elements of the body's type that were kept whole because they are too deep.
    private var tooDeep: Set<String> = []
    private static let textLimit = 65_536
    private static let depthLimit = 64
    private static let modules = ["SwiftUI.", "SwiftUICore."]
    private static let scenes: [String] = ["WindowGroup", "Window", "Settings"]
    /// §5: which arguments of a type are content, and in which role.
    private static let contents: [String: [(argument: Int, role: String)]] = [
        "WindowGroup": [(0, "content")], "Window": [(0, "content")], "Settings": [(0, "content")],
        "VStack": [(0, "content")], "HStack": [(0, "content")], "ZStack": [(0, "content")],
        "LazyVStack": [(0, "content")], "LazyHStack": [(0, "content")], "Group": [(0, "content")],
        "ScrollView": [(0, "content")], "Form": [(0, "content")], "NavigationView": [(0, "content")],
        "List": [(1, "content")], "NavigationStack": [(1, "content")],
        "Section": [(0, "label"), (1, "content"), (2, "label")], "GroupBox": [(0, "label"), (1, "content")],
        "Button": [(0, "label")], "Toggle": [(0, "label")], "Label": [(0, "label"), (1, "icon")],
    ]
    private static let leaves: Set<String> = ["Text", "Image", "Spacer", "Divider", "Color", "EmptyView"]

    private let metadata: SwiftMetadataDocument
    private let functions: SwiftFunctionMap
    /// The descriptors of the image that have each name, and the name of each descriptor.
    private var named: [SMBytes: [UInt64]] = [:]
    private var names: [UInt64: String] = [:]
    /// The descriptors that have a body here.
    private var withBody = Set<UInt64>()
    /// The next `order` for each role under each row.
    private var orders: [Int: [String: Int]] = [:]
    private var evidence = ""
    var result: SwiftViewTrees

    init(_ metadata: SwiftMetadataDocument, _ functions: SwiftFunctionMap, rowLimit: Int) {
        self.rowLimit = rowLimit
        self.metadata = metadata
        self.functions = functions
        result = SwiftViewTrees(image: metadata.image)
        for type in metadata.types {
            named[SMBytes(type.name), default: []].append(type.address)
            names[type.address] = type.name
        }
    }

    // MARK: Roots

    mutating func readBodies() throws {
        var roots: [SwiftViewTreeRoot] = []
        for record in metadata.associatedTypes {
            guard let name = record.protocol.text, let kind = Self.bare(name),
                  kind == "App" || kind == "View" || kind == "Scene" else { continue }
            let descriptor = record.conforming.references.first?.address.flatMap { names[$0] == nil ? nil : $0 }
            for member in record.types where member.name?.utf8.elementsEqual("Body".utf8) == true {
                roots.append(SwiftViewTreeRoot(record: record.address, protocolName: name, isApp: kind == "App",
                                               descriptor: descriptor, body: member.type.text))
            }
        }
        // §3: the apps, then the others, each by descriptor address and record address.
        roots.sort {
            if $0.isApp != $1.isApp { return $0.isApp }
            let left = $0.descriptor ?? 0, right = $1.descriptor ?? 0
            return left != right ? left < right : $0.record < $1.record
        }
        var records: [String: Int] = [:]
        for root in roots {
            if let descriptor = root.descriptor { records[root.protocolName + " " + String(descriptor), default: 0] += 1 }
        }
        for index in roots.indices {
            guard let descriptor = roots[index].descriptor, let body = roots[index].body else { continue }
            if records[roots[index].protocolName + " " + String(descriptor), default: 0] > 1 {
                roots[index].edge = "severalRecords"
            } else if body.utf8.elementsEqual("Swift.Never".utf8) {
                roots[index].edge = "noBody"
            } else if Self.bare(of: Self.plain(SwiftTypeText(String(body.prefix(Self.textLimit))))) == "_ShapeView" {
                roots[index].edge = "shape"
            } else {
                withBody.insert(descriptor)
            }
        }
        for root in roots {
            try Task.checkCancellation()
            guard let descriptor = root.descriptor, let body = root.body, let name = names[descriptor] else {
                result.declined.append(.init(record: root.record, descriptor: root.descriptor, reason: "bodyType"))
                continue
            }
            let before = result.rows.count
            do {
                guard body.unicodeScalars.count <= Self.textLimit else { throw SwiftViewTreeRefusal(reason: "typeText") }
                evidence = "bodyType:0x" + String(root.record, radix: 16)
                var row = SwiftViewTrees.Row(kind: root.isApp ? "app" : "body")
                row.type = name
                // A root is identified by the descriptor that its own record names, whoever shares the name.
                row.descriptor = descriptor
                row.evidence = [evidence]
                if let address = witness(descriptor, root.protocolName) {
                    row.address = address
                    row.evidence.append("witness:0x" + String(address, radix: 16))
                }
                let id = try append(row)
                if let edge = root.edge {
                    try unknown(id, "content", edge)
                } else {
                    let parsed = SwiftTypeText.parsed(body)
                    tooDeep = parsed.tooDeep
                    try walk(parsed.type, id, "body", 0)
                }
            } catch let refusal as SwiftViewTreeRefusal {
                for id in before..<result.rows.count { orders[id] = nil }
                result.rows.removeSubrange(before...)
                result.declined.append(.init(record: root.record, descriptor: descriptor, reason: refusal.reason))
            }
        }
        // §3: after all the rows of the trees, each of several apps gets its edge.
        // Every App record counts, a declined one too: the app that is left is not the only one. Records of one
        // type are one app, and a record without a descriptor is one of its own.
        let apps = roots.filter(\.isApp)
        let types = Set(apps.compactMap(\.descriptor)).count + apps.filter { $0.descriptor == nil }.count
        let entries = types < 2 ? []
            : result.rows.indices.filter { result.rows[$0].parent == nil && result.rows[$0].kind == "app" }
        // All of these edges or none.
        if entries.count > rowLimit - result.rows.count {
            result.declined.append(.init(record: nil, descriptor: nil, reason: "entryPoint:rowLimit"))
        } else {
            for id in entries { try unknown(id, "entryPoint", "severalApps") }
        }
    }

    /// §2: the function that the witness table holds for `body`, when one conformance of the protocol has the
    /// descriptor and the entry is read.
    private func witness(_ descriptor: UInt64, _ protocolName: String) -> UInt64? {
        let found = metadata.conformances.filter {
            $0.type.address == descriptor && $0.protocol.name?.utf8.elementsEqual(protocolName.utf8) == true
        }
        guard found.count == 1,
              let conformance = functions.conformances.first(where: { $0.address == found[0].address }) else { return nil }
        var held: [UInt64?] = []
        for entry in conformance.resilientWitnesses {
            guard let symbol = entry.requirement?.symbol, symbol.hasSuffix("P4body4BodyQzvgTq") else { continue }
            held.append(entry.function.function)
        }
        return held.count == 1 ? held[0] : nil
    }

    // MARK: Rows

    private mutating func append(_ row: SwiftViewTrees.Row) throws -> Int {
        guard result.rows.count < rowLimit else { throw SwiftViewTreeRefusal(reason: "rowLimit") }
        result.rows.append(row)
        return result.rows.count - 1
    }

    private mutating func child(_ kind: String, _ parent: Int, _ role: String) -> SwiftViewTrees.Row {
        var row = SwiftViewTrees.Row(kind: kind)
        row.parent = parent
        row.role = role
        row.order = orders[parent]?[role] ?? 0
        orders[parent, default: [:]][role] = (row.order ?? 0) + 1
        return row
    }

    private mutating func unknown(_ parent: Int, _ role: String, _ reason: String) throws {
        var row = child("unknown", parent, role)
        row.reason = reason
        _ = try append(row)
    }

    // MARK: Types

    /// The name of a type of SwiftUI's own, without its module.
    private static func bare(_ name: String) -> String? {
        for module in modules where name.utf8.starts(with: module.utf8) {
            let rest = String(decoding: name.utf8.dropFirst(module.utf8.count), as: UTF8.self)
            return rest.utf8.contains(0x2E) ? nil : rest
        }
        return nil
    }

    private static func bare(of type: SwiftTypeText) -> String? {
        guard case .nominal(let levels) = type, levels.count == 1 else { return nil }
        return bare(levels[0].name)
    }

    /// One type in parentheses is that type.
    private static func plain(_ type: SwiftTypeText) -> SwiftTypeText {
        var node = type
        while case .tuple(let elements) = node, elements.count == 1, elements[0].label == nil,
              !elements[0].isVariadic {
            node = elements[0].type
        }
        return node
    }

    /// The elements of a tuple of views or scenes.
    private static func elements(_ type: SwiftTypeText) -> [SwiftTypeText]? {
        if case .pack(let types) = type { return types }
        guard let name = bare(of: type), name == "TupleContent" || name == "TupleView" || name == "_TupleScene",
              type.arguments.count == 1 else { return nil }
        switch type.arguments[0] {
        case .pack(let types): return types
        case .tuple(let elements): return elements.map(\.type)
        case let other: return [other]
        }
    }

    /// One row that a modifier position gives to the row of the view.
    private enum Applied {
        case type(SwiftTypeText)
        case opaqueResult(head: String)
    }

    /// The modifiers of a modifier position, innermost first. A `ModifiedContent` there is its two parts.
    private static func flattened(_ type: SwiftTypeText) throws -> [Applied] {
        var out: [Applied] = []
        var pending: [(type: SwiftTypeText, depth: Int)] = [(type, 0)]
        while let next = pending.popLast() {
            let node = plain(next.type)
            guard bare(of: node) == "ModifiedContent", node.arguments.count == 2 else {
                out.append(.type(node))
                continue
            }
            guard next.depth < depthLimit, out.count + pending.count < partLimit else {
                throw SwiftViewTreeRefusal(reason: "typeDepth")
            }
            pending.append((node.arguments[1], next.depth + 1))
            pending.append((node.arguments[0], next.depth + 1))
        }
        return out
    }

    /// The receiver and the head of the opaque result of a method of SwiftUI's `View`.
    private static func viewMethod(_ type: SwiftTypeText) -> (receiver: SwiftTypeText, head: String)? {
        guard case .opaque(let owner, _, let arguments) = type, let receiver = arguments.first,
              owner.utf8.starts(with: "of ".utf8) else { return nil }
        let symbol = String(decoding: owner.utf8.dropFirst(3), as: UTF8.self)
        let swiftUI = ["SwiftUI", "SwiftUICore"]
        guard let parsed = SwiftOpaqueFunctionName.parse(symbol), parsed.isProtocolExtension,
              parsed.type == "View", swiftUI.contains(parsed.module),
              (parsed.declaringModule.isEmpty || swiftUI.contains(parsed.declaringModule)) else { return nil }
        return (receiver, "<<opaque return type " + owner + ">>")
    }

    private static func choiceArguments(_ type: SwiftTypeText) -> [SwiftTypeText]? {
        if case .optional(let wrapped, false) = type { return [wrapped] }
        return bare(of: type) == "_ConditionalContent" && type.arguments.count == 2 ? type.arguments : nil
    }

    /// The rows of the type `type`, at a place with the role `role` under `parent`. In a case of a choice a
    /// tuple is a row, as under a modifier.
    private mutating func walk(_ type: SwiftTypeText, _ parent: Int, _ role: String, _ depth: Int,
                               inCase: Bool = false) throws {
        guard depth < Self.depthLimit else { throw SwiftViewTreeRefusal(reason: "typeDepth") }
        var node = Self.plain(type)
        var applied: [[Applied]] = []  // outermost first
        while true {
            if Self.bare(of: node) == "ModifiedContent", node.arguments.count == 2 {
                applied.append(try Self.flattened(node.arguments[1]))
                node = Self.plain(node.arguments[0])
            } else if let method = Self.viewMethod(node) {
                applied.append([.opaqueResult(head: method.head)])
                node = Self.plain(method.receiver)
            } else {
                break
            }
            guard depth + applied.count < Self.depthLimit else { throw SwiftViewTreeRefusal(reason: "typeDepth") }
        }
        // A type that is too deep to be read is no other type.
        if case .other(let text) = node, tooDeep.contains(text) { throw SwiftViewTreeRefusal(reason: "typeDepth") }
        let inner = depth + applied.count + 1
        let id: Int
        if let elements = Self.elements(node) {
            // A tuple makes no row unless a modifier is applied to it.
            if applied.isEmpty && !inCase {
                for element in elements { try walk(element, parent, role, inner) }
                return
            }
            id = try view(node, "view", parent, role)
            for element in elements { try walk(element, id, "content", inner) }
        } else if Self.choiceArguments(node) != nil {
            // Choices that stand directly in one another are one row, with the leaves from left to right.
            var leaves: [SwiftTypeText] = []
            var mayBeEmpty = false
            var pending: [(type: SwiftTypeText, depth: Int)] = [(node, inner)]
            while let next = pending.popLast() {
                guard next.depth <= Self.depthLimit, leaves.count < Self.partLimit else {
                    throw SwiftViewTreeRefusal(reason: "typeDepth")
                }
                let level = Self.plain(next.type)
                guard let arguments = Self.choiceArguments(level) else {
                    leaves.append(level)
                    continue
                }
                if case .optional = level { mayBeEmpty = true }
                for argument in arguments.reversed() { pending.append((argument, next.depth + 1)) }
            }
            var row = child("choice", parent, role)
            row.type = node.text
            row.evidence = [evidence]
            row.mayBeEmpty = mayBeEmpty
            id = try append(row)
            try unknown(id, "condition", "notInType")
            for leaf in leaves { try walk(leaf, id, "case", inner, inCase: true) }
        } else if Self.bare(of: node) == "ForEach", node.arguments.count == 3 {
            id = try typed("foreach", node, parent, role)
            try unknown(id, "count", "notInType")
            try walk(node.arguments[2], id, "content", inner)
        } else if case .nominal = node {
            let name = Self.bare(of: node)
            let kind = name.map { Self.scenes.contains($0) } == true ? "scene" : "view"
            id = try view(node, kind, parent, role)
            if let name, let places = Self.contents[name] {
                let arguments = node.arguments
                for place in places where place.argument < arguments.count {
                    // An `EmptyView` in one of these places makes no row.
                    if Self.bare(of: Self.plain(arguments[place.argument])) == "EmptyView" { continue }
                    try walk(arguments[place.argument], id, place.role, inner)
                }
            } else if let name, Self.leaves.contains(name) {
            } else if name == "AnyView" {
                try unknown(id, "content", "typeErased")
            } else if let found = own(node) {
                if found.count > 1 {
                    try unknown(id, "content", "sharedName")
                } else if !withBody.contains(found[0]) {
                    try unknown(id, "content", "noBody")
                }
                for argument in Self.substitutions(node) { try walk(argument, id, "generic", inner) }
            } else {
                try unknown(id, "content", "unlistedType")
            }
        } else {
            id = try opaqueRow(node, parent, role)
        }
        // The innermost modifier is the first.
        for entry in applied.reversed().joined() {
            switch entry {
            case .type(let modifier):
                guard case .nominal = modifier else {
                    _ = try opaqueRow(modifier, id, "modifier")
                    continue
                }
                var row = child("modifier", id, "modifier")
                row.type = modifier.text
                row.descriptor = descriptor(modifier)
                row.evidence = [evidence]
                let at = try append(row)
                try unknown(at, "arguments", "notInType")
            case .opaqueResult(let head):
                var row = child("modifier", id, "modifier")
                row.type = head
                row.evidence = [evidence]
                let at = try append(row)
                try unknown(at, "arguments", "notInType")
                try unknown(at, "content", "opaqueArguments")
            }
        }
    }

    /// A type that is not a named type: it stands there, and is no view of that name.
    private mutating func opaqueRow(_ type: SwiftTypeText, _ parent: Int, _ role: String) throws -> Int {
        var row = child("unknown", parent, role)
        row.type = type.text
        row.reason = "opaqueType"
        row.evidence = [evidence]
        return try append(row)
    }

    /// A row that states its type and nothing else.
    private mutating func typed(_ kind: String, _ type: SwiftTypeText, _ parent: Int, _ role: String) throws -> Int {
        var row = child(kind, parent, role)
        row.type = type.text
        row.evidence = [evidence]
        return try append(row)
    }

    /// A `view` or `scene` row with the unknown edges that every such row has.
    private mutating func view(_ type: SwiftTypeText, _ kind: String, _ parent: Int, _ role: String) throws -> Int {
        var row = child(kind, parent, role)
        row.type = type.text
        row.evidence = [evidence]
        if kind == "view" {
            row.descriptor = descriptor(type)
            if own(type) != nil { row.substitutions = Self.substitutions(type).map(\.text) }
        }
        let id = try append(row)
        try unknown(id, "arguments", "notInType")
        try unknown(id, "modifiers", "notInType")
        if kind == "scene" { try unknown(id, "closure", "notProven") }
        return id
    }

    /// The descriptors of the image that have the name of this type.
    private func own(_ type: SwiftTypeText) -> [UInt64]? {
        guard let name = type.name else { return nil }
        return named[SMBytes(name)]
    }

    private func descriptor(_ type: SwiftTypeText) -> UInt64? {
        guard let found = own(type), found.count == 1 else { return nil }
        return found[0]
    }

    private static func substitutions(_ type: SwiftTypeText) -> [SwiftTypeText] {
        guard case .nominal(let levels) = type else { return [] }
        return levels.flatMap(\.arguments)
    }
}
