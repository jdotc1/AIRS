import CryptoKit
import Foundation

public struct SwiftMetadataReader: Sendable {
    public init() {}

    /// One thin Mach-O image: exactly the bytes of the selected slice.
    public func read(_ image: [UInt8]) throws -> SwiftMetadataDocument {
        var reading = SMReading(try SMImage(image))
        return try reading.document()
    }
}

/// The limits of §3.1. Both are properties of the finished document, so an early count may refuse first.
struct SMBudget {
    static let items = 2_000_000
    static let strings = 134_217_728
    private var usedItems = 0
    private var usedStrings = 0

    static func require(_ condition: Bool) throws {
        if !condition { throw SwiftMetadataRefusal(code: "documentLimit") }
    }
    mutating func add(_ value: SMJSON) throws {
        usedItems += 1
        value.measure(items: &usedItems, strings: &usedStrings)
        try Self.require(usedItems <= Self.items && usedStrings <= Self.strings)
    }
}

struct SMReading {
    var resolver: SMResolver
    var budget = SMBudget()
    var result: SwiftMetadataDocument
    var recordCount = 0
    /// The item limit that the finished document is counted against; only a test lowers it.
    var itemLimit = SMBudget.items
    /// The context table's own bound (§12.4), what is spent of it, and the requirement texts read.
    var additionLimit = 1 << 24
    var added = 0
    var additionTexts: [UInt64: String?] = [:]
    /// Field descriptors that entries of `types` point to.
    var namedDescriptors = Set<UInt64>()
    private var seenTypes = Set<UInt64>()
    var seenProtocols = Set<UInt64>()
    var seenConformances = Set<UInt64>()

    init(_ image: SMImage, pointerVersion: Int = 1) {
        resolver = SMResolver(image: image, pointerVersion: pointerVersion)
        let digest = SHA256.hash(data: image.bytes).map { String(format: "%02x", $0) }.joined()
        let pointers = resolver.pointers
        result = .init(image: .init(
            architecture: image.architecture, fileType: [2: "execute", 6: "dylib", 8: "bundle"][image.fileType] ?? "",
            bytes: image.bytes.count, sha256: digest, uuid: image.uuid, imageBase: image.imageBase,
            platform: image.platform, minimumOS: image.minimumOS, sdk: image.sdk, swiftABI: image.swiftABI,
            swiftLanguage: image.swiftLanguage,
            pointers: .init(encoding: pointers.encoding, formats: pointers.formats,
                            importsFormat: pointers.importsFormat, importCount: pointers.importCount,
                            declined: pointers.declined)))
    }

    var image: SMImage { resolver.image }

    mutating func document() throws -> SwiftMetadataDocument {
        result.uninterpretedSections = uninterpreted()
        for name in ["__swift5_types", "__swift5_types2"] {
            try fixedSection(name, size: 4) { reading, record in try reading.type(record, section: name) }
        }
        try fixedSection("__swift5_protos", size: 4) { reading, record in try reading.protocolRecord(record) }
        try fixedSection("__swift5_proto", size: 4) { reading, record in try reading.conformance(record) }
        let associated = try walkedSection("__swift5_assocty")
        let builtin = try fixedSection("__swift5_builtin", size: 20, keep: false) { reading, record in
            try reading.builtin(record)
        }
        let fields = try walkedSection("__swift5_fieldmd")
        // `sections` follows the table of §3.
        if let fields { result.sections.append(fields) }
        if let associated { result.sections.append(associated) }
        if let builtin { result.sections.append(builtin) }

        result.types.sort { $0.address < $1.address }
        result.protocols.sort { $0.address < $1.address }
        result.conformances.sort { $0.address < $1.address }
        result.associatedTypes.sort { $0.address < $1.address }
        result.builtinLayouts.sort { $0.address < $1.address }
        result.unattachedFields.sort { $0.address < $1.address }
        result.typeReferences = SwiftMetadataDocument.count(result.writtenTypeReferences)

        // §12.4: the limits are counted without the facts that never refuse an image.
        let places = result.sections.map(\.declinedAt)
        for index in result.sections.indices { result.sections[index].declinedAt = [:] }
        var items = recordCount, strings = 0
        result.json.measure(items: &items, strings: &strings)
        try SMBudget.require(items <= itemLimit && strings <= SMBudget.strings)
        try locations(places, items: items, strings: strings)
        return result
    }

    private func uninterpreted() -> [String] {
        let known = SMImage.recordSections + ["__swift5_typeref", "__swift5_reflstr"]
        var skipped = Set<[UInt8]>()
        var found = Set<[UInt8]>()
        let text = Array("__TEXT".utf8)
        func escaped(_ name: [UInt8]) -> [UInt8] {
            name.flatMap { byte -> [UInt8] in
                if byte >= 0x21 && byte <= 0x7e && byte != 0x2c && byte != 0x25 { return [byte] }
                return Array(String(format: "%%%02x", byte).utf8)
            }
        }
        for section in image.sections where section.name.starts(with: Array("__swift".utf8)) {
            if section.segmentName == text, known.contains(where: { section.name.elementsEqual($0.utf8) }),
               skipped.insert(section.name).inserted { continue }
            found.insert(escaped(section.segmentName) + [0x2c] + escaped(section.name))
        }
        return found.sorted { $0.lexicographicallyPrecedes($1) }.map { String(decoding: $0, as: UTF8.self) }
    }

    private mutating func count(records amount: Int) throws {
        recordCount += amount
        try SMBudget.require(recordCount <= SMBudget.items)
    }

    /// Reads a section of fixed records; the section is appended unless the caller orders it.
    @discardableResult
    private mutating func fixedSection(_ name: String, size: Int, keep: Bool = true,
                                       _ read: (inout SMReading, UInt64) throws -> Void) throws -> SwiftMetadataSection? {
        guard let section = image.textSection(name) else { return nil }
        var summary = SwiftMetadataSection(name: name, address: section.address, bytes: section.size)
        if section.address % 4 != 0 {
            summary.records = 1
            summary.decline("misalignedAddress", at: section.address)
            try count(records: 1)
        } else {
            // The section lies inside its segment's file-backed part, so its size is bounded by the image.
            let whole = Int(section.size) / size, remainder = Int(section.size) % size
            summary.records = whole + (remainder == 0 ? 0 : 1)
            try count(records: summary.records)
            for index in 0..<whole {
                try Task.checkCancellation()
                do {
                    try read(&self, section.address + UInt64(index * size))
                    summary.read += 1
                } catch let declined as SMDeclined {
                    summary.decline(declined.reason, at: section.address + UInt64(index * size))
                }
            }
            if remainder != 0 { summary.decline("partialRecord", at: section.address + UInt64(whole * size)) }
        }
        if keep { result.sections.append(summary) }
        return summary
    }

    /// Field descriptors and associated type records: a head, a record size and a count.
    private mutating func walkedSection(_ name: String) throws -> SwiftMetadataSection? {
        guard let section = image.textSection(name) else { return nil }
        var summary = SwiftMetadataSection(name: name, address: section.address, bytes: section.size)
        let isFields = name == "__swift5_fieldmd"
        var offset: UInt64 = 0
        func stop(_ reason: String) throws {
            summary.records += 1
            summary.decline(reason, at: section.address + offset)
            try count(records: 1)
        }
        if section.address % 4 != 0 { try stop("misalignedAddress"); return summary }
        while offset < section.size {
            try Task.checkCancellation()
            let left = section.size - offset
            guard left >= 16 else { try stop("partialRecord"); break }
            let at = section.address + offset
            let entrySize: UInt64 = isFields ? 12 : 8
            let recordSize = isFields ? UInt64(try image.half(at + 10)) : UInt64(try image.word(at + 12))
            guard recordSize == entrySize else { try stop("recordSize"); break }
            let entries = UInt64(try image.word(at + (isFields ? 12 : 8)))
            guard entries * entrySize <= left - 16 else { try stop("partialRecord"); break }
            summary.records += 1
            try count(records: 1)
            do {
                if isFields { try fieldDescriptor(at, count: Int(entries)) }
                else { try associated(at, count: Int(entries)) }
                summary.read += 1
            } catch let declined as SMDeclined {
                summary.decline(declined.reason, at: at)
            }
            offset += 16 + entries * entrySize
        }
        return summary
    }

    // MARK: Types

    private mutating func type(_ record: UInt64, section: String) throws {
        let value = Int32(bitPattern: try image.word(record))
        guard value != 0 else { throw SMDeclined("nullReference") }
        guard value & 3 <= 1 else { throw SMDeclined("typeRecordKind") }
        var address = try SMImage.add(record, Int(value & ~3))
        if value & 3 == 1 {
            guard case .local(let target) = try resolver.resolve(address) else {
                throw SMDeclined("importedTypeRecord")
            }
            address = target
        }
        guard seenTypes.insert(address).inserted else { throw SMDeclined("duplicateRecord") }
        let context = try resolver.context(address, level: 0)
        guard context.kind >= 16 else { throw SMDeclined("contextKind:\(context.kind)") }

        let flags = try image.word(address)
        let isClass = context.kind == 16, isEnum = context.kind == 18
        var entry = SwiftMetadataType(address: address, kind: isClass ? "class" : isEnum ? "enum" : "struct",
                                      name: try resolver.graph.text(context.node, &resolver.work), section: section, flags: flags)
        entry.module = context.module
        entry.private = context.isPrivate
        let specific = flags >> 16
        let generic = flags & 0x80 != 0
        var known: UInt32 = 0x1c
        var traits: [String] = generic ? ["generic"] : []
        if specific & 3 == 1 { known |= 3; traits.append("singletonInitialization") }
        if specific & 3 == 2 { known |= 3; traits.append("foreignInitialization") }
        var named = [(2, "importInfo"), (3, generic ? "prespecialized" : "singletonMetadataPointer"), (4, "layoutString")]
        if isClass {
            let classTraits = [(6, "defaultOverrideTable"), (7, "actor"), (8, "defaultActor"), (12, "negativeImmediateMembers"),
                               (13, "resilientSuperclass"), (14, "overrideTable"), (15, "vtable")]
            named += classTraits
            for (bit, _) in classTraits { known |= 1 << bit }
            if specific & (1 << 13) != 0 { known |= 0xe00 }
        }
        traits += named.filter { specific & (1 << $0.0) != 0 }.map(\.1)
        let unrecognized = specific & ~known
        if unrecognized != 0 { entry.unrecognizedFlags = unrecognized << 16 }
        var declined: [String] = []

        do {
            if let accessor = try resolver.direct(address + 12) {
                guard image.isMapped(accessor, 1) else { throw SMDeclined("unmappedAddress") }
                entry.accessor = accessor
            }
        } catch let failure as SMDeclined {
            declined.append("accessor:" + failure.reason)
        }
        if isClass {
            if try image.word(address + 20) != 0 { entry.superclass = try resolver.pointedTypeRef(address + 20) }
        }

        let fieldCount: Int
        if isEnum {
            let word = try image.word(address + 20)
            let payload = Int(word & 0xff_ffff)
            if word >> 24 != 0 { entry.payloadSizeOffset = Int(word >> 24) }
            let empty = Int(try image.word(address + 24))
            entry.payloadCases = payload
            entry.emptyCases = empty
            fieldCount = payload + empty
        } else {
            fieldCount = Int(try image.word(address + (isClass ? 36 : 20)))
            entry.fieldOffsetVector = Int(try image.word(address + (isClass ? 40 : 24)))
        }

        if unrecognized != 0 {
            declined.append("trailing:unrecognizedFlags")
        } else {
            let fixed = UInt64(isClass ? 44 : 28)
            var layout: SMGenericLayout?
            var complete = true
            if generic {
                do {
                    let found = try resolver.genericLayout(smStep(address, Int(fixed) + 8))
                    let generics = try genericEntry(found, context: context)
                    // An empty context is left out of the document, so it is absent here too.
                    if !generics.isEmpty { entry.generic = generics }
                    layout = found
                } catch let failure as SMDeclined {
                    declined.append("generic:" + failure.reason)
                    complete = false
                }
            }
            if complete && flags & 0x20 != 0 {
                do {
                    if isClass { throw SMDeclined("invertedProtocols") }
                    var position = layout?.end ?? smStep(address, Int(fixed))
                    if specific & 3 == 2 { position = smStep(position, 4) }
                    if specific & 3 == 1 { position = smStep(position, 12) }
                    if generic && specific & 8 != 0 { throw SMDeclined("prespecialized") }
                    let set = try image.half(position)
                    guard set != 0, set & ~3 == 0 else { throw SMDeclined("invertedProtocols") }
                    if set & 1 != 0 { traits.append("noncopyable") }
                    if set & 2 != 0 { traits.append("nonescapable") }
                } catch let failure as SMDeclined {
                    declined.append("trailing:" + failure.reason)
                }
            }
        }

        do {
            if let descriptor = try resolver.direct(address + 16) {
                namedDescriptors.insert(descriptor)
                try image.requireRecord(descriptor, 16)
                let kind = try image.half(descriptor + 8)
                let fits: [UInt16] = isClass ? [1, 7] : isEnum ? [2, 3] : [0]
                guard fits.contains(kind) else { throw SMDeclined("fieldKind") }
                guard try image.half(descriptor + 10) == 12 else { throw SMDeclined("fieldRecordSize") }
                guard Int(try image.word(descriptor + 12)) == fieldCount else { throw SMDeclined("fieldCount") }
                guard fieldCount <= image.bytes.count / 12, image.isMapped(smStep(descriptor, 16), fieldCount * 12)
                else { throw SMDeclined("unmappedAddress") }
                entry.fields = try fields(smStep(descriptor, 16), count: fieldCount, nullTypeAllowed: isEnum)
                entry.fieldMetadata = "read"
            }
        } catch let failure as SMDeclined {
            entry.fieldMetadata = "declined:" + failure.reason
        }
        entry.traits = Self.sorted(traits)
        entry.declined = Self.sorted(declined)
        try budget.add(entry.json)
        result.types.append(entry)
    }

    static func sorted(_ values: [String]) -> [String] {
        Set(values).sorted { $0.utf8.lexicographicallyPrecedes($1.utf8) }
    }

    private mutating func genericEntry(_ layout: SMGenericLayout, context: SMContext) throws -> SwiftMetadataGeneric {
        let names = try resolver.parameterNames(context, count: layout.parameters.count)
        let parameters = zip(names, layout.parameters).map { name, byte in
            SwiftMetadataParameter(name: name, kind: ["type", "pack", "value"][Int(byte & 0x3f)], key: byte & 0x80 != 0)
        }
        return .init(parameters: parameters,
                     requirements: try requirements(layout.requirements, count: layout.requirementCount),
                     conditionalProtocols: layout.conditionalProtocols)
    }

    /// Entries of a list whose bytes the caller has found mapped.
    mutating func requirements(_ start: UInt64, count: Int) throws -> [SwiftMetadataRequirement] {
        try SMBudget.require(count <= SMBudget.items)
        var found: [SwiftMetadataRequirement] = []
        var early = SMBudget()
        for index in 0..<count {
            if index & 63 == 0 { try Task.checkCancellation() }
            found.append(try resolver.requirement(start + UInt64(index * 12)))
            try early.add(found[index].json)
        }
        return found
    }

    mutating func fields(_ start: UInt64, count: Int, nullTypeAllowed: Bool) throws -> [SwiftMetadataField] {
        try SMBudget.require(count <= SMBudget.items)
        var found: [SwiftMetadataField] = []
        var early = SMBudget()
        for index in 0..<count {
            if index & 63 == 0 { try Task.checkCancellation() }
            let at = start + UInt64(index * 12)
            var entry = SwiftMetadataField()
            let flags = try image.word(at)
            entry.indirect = flags & 1 != 0
            entry.mutable = flags & 2 != 0
            entry.artificial = flags & 4 != 0
            if flags & ~7 != 0 { entry.declined = "fieldFlags" }
            do {
                if let name = try resolver.direct(at + 8) {
                    let text = try resolver.string(name)
                    if !text.isEmpty { entry.name = text }
                }
            } catch let failure as SMDeclined {
                entry.declined = entry.declined ?? failure.reason
            }
            if try image.word(at + 4) != 0 || !nullTypeAllowed { entry.type = try resolver.pointedTypeRef(at + 4) }
            try early.add(entry.json)
            found.append(entry)
        }
        return found
    }
}
