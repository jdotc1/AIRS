import Foundation

/// A declaration as lines of runs, so a view can color it and a file can hold its text.
public struct SwiftDeclaration: Sendable, Equatable {
    public enum Role: String, Sendable { case keyword, type, name, parameter, number, comment, plain }

    public struct Run: Sendable, Equatable {
        public let text: String
        public let role: Role

        public static func == (left: Run, right: Run) -> Bool { left.text.isSame(right.text) && left.role == right.role }

        /// Names come from the image, so a character that would break or reorder a line is written as an escape.
        init(_ text: String, _ role: Role) {
            self.text = SwiftDeclaration.visible(text)
            self.role = role
        }
    }

    /// The most combining marks that are written as they are after one another.
    private static let longestRun = 16

    /// A text of the document as it can be shown: what would break or reorder a line is an escape, and so
    /// is each combining mark of a run after the first 16.
    public static func visible(_ text: String) -> String {
        if text.utf8.allSatisfy({ $0 >= 0x20 && $0 < 0x7F }) { return text }
        var result = ""
        var marks = 0
        // Piece by piece: a name can consist of marks, and an interpolation for each takes long.
        func escape(_ scalar: Unicode.Scalar) {
            result += "\\u{"
            result += String(scalar.value, radix: 16)
            result += "}"
        }
        for scalar in text.unicodeScalars {
            marks = extends(scalar) ? marks + 1 : 0
            switch scalar.value {
            case 0..<0x20, 0x7F...0x9F, 0x061C, 0x200E, 0x200F, 0x2028...0x202E, 0x2066...0x2069: escape(scalar)
            default: if marks > longestRun { escape(scalar) } else { result.unicodeScalars.append(scalar) }
            }
        }
        return result
    }

    /// Whether the scalar extends the character before it: a mark, a variation selector or a joiner.
    private static func extends(_ scalar: Unicode.Scalar) -> Bool {
        guard scalar.value >= 0x300 else { return false }
        let properties = scalar.properties
        switch properties.generalCategory {
        case .nonspacingMark, .spacingMark, .enclosingMark: return true
        default: return properties.isGraphemeExtend || properties.isJoinControl
        }
    }

    public let lines: [[Run]]

    public var text: String {
        lines.map { $0.map(\.text).joined() }.joined(separator: "\n")
    }
}

extension SwiftInterface {
    public func declaration(of entry: SwiftInterfaceEntry, names choice: SwiftNameStyle.Choice,
                            longestType: Int?) -> SwiftDeclaration {
        declaration(of: entry, names: choice, longestType: longestType, outer: SwiftOuterRequirements())
    }

    private func declaration(of entry: SwiftInterfaceEntry, names choice: SwiftNameStyle.Choice,
                             longestType: Int?, outer: SwiftOuterRequirements) -> SwiftDeclaration {
        var writer = SwiftDeclarationWriter(
            interface: self, entry: entry,
            scope: .init(choice: choice, module: entry.module, isProtocol: entry.kind == .protocol),
            longest: longestType, outer: outer)
        return .init(lines: writer.write())
    }

    /// The whole image as text; `name` is the file's name for the head comment. No type is cut. A text of
    /// more bytes than a document can have is refused with `documentLimit`.
    public func text(of name: String, names: SwiftNameStyle.Choice) throws -> String {
        var lines = [
            "// " + SwiftDeclaration.Run(name, .comment).text,
            SwiftDeclaration.Run("// \(document.image.architecture), sha256 \(document.image.sha256)", .comment).text,
            "// Read from Swift metadata by \(SwiftMetadataDocument.model).",
            "// An image does not record access levels other than private, the names of functions and computed",
            "// properties, default values, or the order between cases with and without a payload."
        ]
        for section in document.sections where !section.declined.isEmpty {
            let declined = section.declined.values.reduce(0, +)
            let reasons = SwiftMetadataReason.counted(section.declined).joined(separator: "; ")
            lines.append("// " + SwiftDeclaration.visible(
                "\(declined) of \(section.records) records of \(section.name) could not be read: \(reasons)"))
        }
        let grouped = Set(entries.map { $0.module.map { SMBytes($0) } }).count > 1
        let outer = SwiftOuterRequirements()
        var module: SMBytes??
        var bytes = 0
        for entry in entries {
            lines.append("")
            if grouped, module != .some(entry.module.map { SMBytes($0) }) {
                module = .some(entry.module.map { SMBytes($0) })
                lines.append("// MARK: - " + SwiftDeclaration.Run(entry.module ?? "No module", .comment).text)
                lines.append("")
            }
            let text = declaration(of: entry, names: names, longestType: nil, outer: outer).text
            bytes += text.utf8.count
            guard bytes <= SwiftMetadataDocument.maximumBytes else { throw SwiftMetadataRefusal(code: "documentLimit") }
            lines.append(text)
        }
        let missing = unplaced.filter { !$0.isExpected }
        if !missing.isEmpty {
            lines += ["", "// MARK: - Records that are not with any declaration", ""]
            lines += missing.map { "// " + $0.line }
        }
        let expected = unplaced.filter(\.isExpected)
        if !expected.isEmpty {
            let sizes = expected.count { $0.record == .builtinLayout }
            let kinds = [(sizes, "size record"), (expected.count - sizes, "field description")].filter { $0.0 > 0 }
                .map { "\($0.0) \($0.1)\($0.0 == 1 ? "" : "s")" }.joined(separator: " and ")
            let records = expected.count == 1 ? "1 record" : "\(expected.count) records"
            lines += ["", "// Not listed, as a complete image holds such records too: \(records) without a declaration (\(kinds))."]
        }
        return lines.joined(separator: "\n") + "\n"
    }
}

/// The requirements of types that have others inside, kept while several entries are written.
private final class SwiftOuterRequirements {
    private var known: [UInt64: Set<[UInt8]>] = [:]

    func of(_ type: SwiftMetadataType) -> Set<[UInt8]> {
        if let held = known[type.address] { return held }
        let held = Set((type.generic?.requirements ?? []).map(Self.bytes))
        known[type.address] = held
        return held
    }

    /// A requirement as the document writes it.
    static func bytes(_ requirement: SwiftMetadataRequirement) -> [UInt8] {
        var written: [UInt8] = []
        requirement.json.write(into: &written)
        return written
    }
}

/// Writes one entry. A part that is missing gets a comment where it would have stood.
private struct SwiftDeclarationWriter {
    fileprivate typealias Run = SwiftDeclaration.Run

    private struct Line {
        var runs: [Run] = []
        var notes: [String] = []

        mutating func add(_ text: String, _ role: SwiftDeclaration.Role = .plain) { runs.append(.init(text, role)) }
        mutating func keyword(_ text: String) { add(text, .keyword); add(" ") }

        var finished: [Run] {
            guard !notes.isEmpty else { return runs }
            let comment = "// " + notes.joined(separator: "; ")
            return runs + (runs.isEmpty ? [] : [.init(" ", .plain)]) + [.init(comment, .comment)]
        }
    }

    private struct Alias {
        let name: String?
        let type: SwiftMetadataTypeRef
        let declined: String?
        var protocols: [String]
    }

    let interface: SwiftInterface
    let entry: SwiftInterfaceEntry
    let scope: SwiftNameStyle.Scope
    let longest: Int?
    let outer: SwiftOuterRequirements
    private var lines: [[Run]] = []
    /// The bytes of the blocks that were written. Each extension repeats the name of its type, and a saved
    /// document can have a long name and any number of conformances, so their number is limited by it.
    private var written = 0
    private static let longestDeclaration = 1 << 24

    init(interface: SwiftInterface, entry: SwiftInterfaceEntry, scope: SwiftNameStyle.Scope, longest: Int?,
         outer: SwiftOuterRequirements) {
        self.interface = interface
        self.entry = entry
        self.scope = scope
        self.longest = longest
        self.outer = outer
    }

    mutating func write() -> [[Run]] {
        if let item = entry.protocol { writeProtocol(item) }
        else if let type = entry.type { writeType(type) }
        else { writeExtended() }
        return lines
    }

    // MARK: Types

    private mutating func writeType(_ type: SwiftMetadataType) {
        let conformances = sorted(entry.conformances)
        let apart = conformances.filter(Self.standsApart)
        let inline = conformances.filter { !Self.standsApart($0) }
        let apartRecords = records(for: apart)
        // What no extension takes belongs to the type, also when its conformance is missing.
        let taken = Set(apartRecords.flatMap { $0 }.map(\.address))
        let own = ownGeneric(type)

        var header = Line()
        if entry.isPrivate { header.keyword("private") }
        let keywords: [SMBytes: String] = ["struct": "struct", "enum": "enum"]
        header.keyword(keywords[SMBytes(type.kind)] ?? (entry.kind == .actor ? "actor" : "class"))
        header.add(display(entry.name), .name)
        if !own.parameters.isEmpty {
            header.add("<")
            for (number, parameter) in own.parameters.enumerated() {
                if number > 0 { header.add(", ") }
                if parameter.kind.isSame("pack") { header.keyword("each") }
                if parameter.kind.isSame("value") { header.keyword("let") }
                header.add(parameter.name ?? "_", .parameter)
                if parameter.kind.isSame("value") { header.add(": "); add(typed("Swift.Int"), to: &header) }
            }
            header.add(">")
        }
        var inherited: [Line] = []
        if let superclass = type.superclass?.text {
            var item = Line()
            add(typed(superclass), to: &item)
            inherited.append(item)
        }
        for conformance in inline where conformance.protocol.name != nil {
            inherited.append(protocolItem(conformance))
        }
        for (trait, name) in [("noncopyable", "Copyable"), ("nonescapable", "Escapable")] where type.traits.contains(where: trait.isSame) {
            var item = Line()
            item.add("~")
            item.add(scope.choice == .full ? "Swift." + name : name, .type)
            inherited.append(item)
        }
        append(inherited, to: &header)
        appendWhere(own.requirements, to: &header)

        var body: [Line] = []
        if let comment = own.comment { body.append(note(comment)) }
        if let reason = type.superclass?.declined { body.append(note("superclass not read: " + words(reason))) }
        for declined in type.declined {
            if declined.begins("generic:") { body.append(note("generic signature not read: " + words(declined))) }
            if declined.begins("trailing:") { body.append(note("rest of the descriptor not read: " + words(declined))) }
        }
        for requirement in own.requirements where requirement.text == nil {
            body.append(missing(requirement, "requirement"))
        }
        for conformance in inline {
            if conformance.protocol.name == nil { body.append(unnamedProtocol(conformance)) }
            if let reason = conformance.globalActor?.declined {
                body.append(note("global actor of a conformance not read: " + words(reason)))
            }
            for declined in conformance.declined where declined.begins("trailing:") || declined.begins("globalActor:") {
                body.append(note("attributes of a conformance not read: " + words(declined)))
            }
        }
        if type.kind.isSame("enum") { body += cases(type) } else { body += fields(type) }
        if !type.fieldMetadata.isSame("read") { body += unreadFields(type) }
        body += aliases(entry.associatedTypes.filter { !taken.contains($0.address) })
        block(header, body)

        writeExtensions(apart, apartRecords)
        let conditional = type.generic?.conditionalProtocols ?? []
        if !conditional.isEmpty, !apart.isEmpty { lines.append([]) }
        for name in conditional {
            lines.append(note("\(name) under conditions").finished)
        }
    }

    /// The parameters and requirements this type adds to those of the type around it.
    private func ownGeneric(_ type: SwiftMetadataType)
        -> (parameters: [SwiftMetadataParameter], requirements: [SwiftMetadataRequirement], comment: String?) {
        let parameters = type.generic?.parameters ?? []
        let requirements = type.generic?.requirements ?? []
        if let around = enclosing(type) {
            let count = around.generic?.parameters.count ?? 0
            let held = requirements.isEmpty ? [] : outer.of(around)
            let unread = around.declined.contains { $0.begins("generic:") } || around.unrecognizedFlags != nil
            return (Array(parameters.dropFirst(count)),
                    requirements.filter { !held.contains(SwiftOuterRequirements.bytes($0)) },
                    unread && !parameters.isEmpty ? "some parameters can belong to the enclosing type" : nil)
        }
        guard type.name.begins("(extension in "), !parameters.isEmpty else { return (parameters, requirements, nil) }
        let deepest = parameters.map { Self.depth($0.name) }.max() ?? 0
        // The document cannot tell the type's own parameters from those of an extended type that is nested.
        return (parameters.filter { Self.depth($0.name) == deepest }, requirements,
                "some parameters can belong to the extended type")
    }

    /// The type whose name is the longest proper prefix of this one's. A type declared in an extension
    /// is inside the extended type, so `(extension in M):` is not part of that name when the type is here.
    private func enclosing(_ type: SwiftMetadataType) -> SwiftMetadataType? {
        var names = [type.name]
        if type.name.begins("(extension in "), case .extensionOf(let module) = SwiftNameScanner.tokens(type.name).first {
            names.append(type.name.afterBytes("(extension in \(module)):".utf8.count))
        }
        let count = type.generic?.parameters.count ?? 0
        for name in names {
            for prefix in Self.prefixes(name) {
                if let found = interface.type(named: prefix, parametersAtMost: count) { return found }
            }
        }
        return nil
    }

    /// The names in front of each `.` outside backticks and guillemets, longest first.
    private static func prefixes(_ name: String) -> [String] {
        var ends: [String.Index] = []
        var quoted = false, guillemets = 0
        var before: UInt8 = 0
        for index in name.utf8.indices {
            let byte = name.utf8[index]
            switch byte {
            case 0x60: quoted.toggle() // `
            case 0xAB where before == 0xC2: guillemets += 1 // «
            case 0xBB where before == 0xC2: guillemets -= 1 // »
            case 0x2E where !quoted && guillemets == 0: ends.append(index) // .
            default: break
            }
            before = byte
        }
        // A chain has at most 64 contexts, so a longer list comes from dots that are not separators.
        return ends.suffix(64).reversed().map { String(decoding: name.utf8[..<$0], as: UTF8.self) }
    }

    private static func depth(_ name: String?) -> Int {
        Int(String((name ?? "").drop { !$0.isNumber })) ?? 0
    }

    private mutating func fields(_ type: SwiftMetadataType) -> [Line] {
        type.fields.map { field in
            var line = Line()
            var text = field.type?.text
            // `weak`, `unowned` and `unowned(unsafe)` are written in front of `var`.
            for modifier in ["weak", "unowned", "unowned(unsafe)"] {
                guard let written = text, written.begins(modifier + " ") else { continue }
                for run in SwiftNameStyle.runs(modifier, index: interface.names, scope: scope) { line.runs.append(run) }
                line.add(" ")
                text = written.afterBytes(modifier.utf8.count + 1)
                break
            }
            line.keyword(field.mutable ? "var" : "let")
            line.add(field.name ?? "_", .name)
            line.add(": ")
            if let text {
                add(typed(text), to: &line)
            } else {
                line.add("_")
                line.notes.append("type not read: " + words(field.type?.declined ?? "nullReference"))
            }
            annotate(&line, field)
            return line
        }
    }

    private func annotate(_ line: inout Line, _ field: SwiftMetadataField) {
        if let reason = field.declined {
            line.notes.append((reason.isSame("fieldFlags") ? "some flags not read: " : "name not read: ") + words(reason))
        } else if field.name == nil {
            line.notes.append("name not recorded")
        }
        if field.artificial { line.notes.append("added by the compiler") }
        let lazy = "$__lazy_storage_$_"
        if let name = field.name, name.begins(lazy) {
            line.notes.append("storage of lazy var " + name.afterBytes(lazy.utf8.count))
        }
    }

    private mutating func cases(_ type: SwiftMetadataType) -> [Line] {
        type.fields.map { field in
            var line = Line()
            if field.indirect { line.keyword("indirect") }
            line.keyword("case")
            line.add(field.name ?? "_", .name)
            if let payload = field.type {
                if let text = payload.text {
                    // A tuple of several elements, or with a label, is already the list of the case.
                    var isList = false
                    if case .tuple(let elements) = SwiftTypeText(text) {
                        isList = elements.count > 1 || elements.first?.label != nil
                    }
                    if !isList { line.add("(") }
                    add(typed(text), to: &line)
                    if !isList { line.add(")") }
                } else {
                    line.add("(_)")
                    line.notes.append("type not read: " + words(payload.declined ?? "nullReference"))
                }
            }
            annotate(&line, field)
            return line
        }
    }

    private func unreadFields(_ type: SwiftMetadataType) -> [Line] {
        var result: [Line] = []
        let isEnum = type.kind.isSame("enum")
        if isEnum, let payload = type.payloadCases, let empty = type.emptyCases {
            let noun = payload == 1 ? "case" : "cases"
            result.append(note("\(payload) \(noun) with a payload and \(empty) without; names are not recorded"))
        }
        if type.fieldMetadata.begins("declined:") {
            result.append(note("\(isEnum ? "cases" : "fields") not read: " + words(type.fieldMetadata)))
        } else if result.isEmpty {
            result.append(note("\(isEnum ? "cases" : "fields") are not recorded"))
        }
        return result
    }

    // MARK: Conformances and associated types

    /// A conformance with conditions or `retroactive` is written as an extension of its own. The flags say
    /// that there are conditions also when the list of them was not read.
    private static func standsApart(_ conformance: SwiftMetadataConformance) -> Bool {
        !conformance.conditions.isEmpty || (conformance.flags >> 8) & 0xFF != 0
            || conformance.declined.contains { $0.begins("conditions:") }
            || conformance.traits.contains { $0.isSame("retroactive") }
    }

    private func sorted(_ conformances: [SwiftMetadataConformance]) -> [SwiftMetadataConformance] {
        conformances.enumerated().sorted { left, right in
            let a = left.element.protocol.name ?? "", b = right.element.protocol.name ?? ""
            return a.utf8.elementsEqual(b.utf8) ? left.offset < right.offset : a.utf8.lexicographicallyPrecedes(b.utf8)
        }.map(\.element)
    }

    /// The associated type records of each of these conformances.
    private func records(for conformances: [SwiftMetadataConformance]) -> [[SwiftMetadataAssociatedTypes]] {
        var named: [SMBytes: [SwiftMetadataAssociatedTypes]] = [:]
        for record in entry.associatedTypes {
            if let name = record.protocol.text { named[SMBytes(name), default: []].append(record) }
        }
        return conformances.map { conformance in
            conformance.protocol.name.flatMap { named.removeValue(forKey: SMBytes($0)) } ?? []
        }
    }

    private func protocolItem(_ conformance: SwiftMetadataConformance) -> Line {
        var item = Line()
        if let actor = conformance.globalActor?.text {
            item.add("@")
            item.runs += typed(actor)
            item.add(" ")
        }
        item.runs += typed(conformance.protocol.name ?? "")
        return item
    }

    private func unnamedProtocol(_ conformance: SwiftMetadataConformance) -> Line {
        note("conforms to a protocol that was not read: " + words(conformance.protocol.declined ?? "nullReference"))
    }

    /// One line for a name and type, with every protocol that declares it.
    private func aliases(_ records: [SwiftMetadataAssociatedTypes]) -> [Line] {
        var found: [Alias] = []
        var position: [SMBytes: Int] = [:]
        let order = records.enumerated().sorted { left, right in
            let a = left.element.protocol.text ?? "", b = right.element.protocol.text ?? ""
            return a.utf8.elementsEqual(b.utf8) ? left.offset < right.offset : a.utf8.lexicographicallyPrecedes(b.utf8)
        }.map(\.element)
        for record in order {
            let owner = record.protocol.text.map(display)
                ?? "protocol not read: " + words(record.protocol.declined ?? "nullReference")
            for member in record.types {
                if let name = member.name, let type = member.type.text {
                    let key = SMBytes(name + "\u{0}" + type)
                    if let at = position[key] {
                        found[at].protocols.append(owner)
                        continue
                    }
                    position[key] = found.count
                }
                found.append(.init(name: member.name, type: member.type, declined: member.declined, protocols: [owner]))
            }
        }
        return found.map { alias in
            var line = Line()
            line.keyword("typealias")
            line.add(alias.name ?? "_", .name)
            line.add(" = ")
            line.notes.append(alias.protocols.joined(separator: ", "))
            if let text = alias.type.text {
                add(typed(text), to: &line)
            } else {
                line.add("_")
                line.notes.append("type not read: " + words(alias.type.declined ?? "nullReference"))
            }
            if let reason = alias.declined { line.notes.append("name not read: " + words(reason)) }
            return line
        }
    }

    private mutating func writeExtensions(_ conformances: [SwiftMetadataConformance],
                                          _ records: [[SwiftMetadataAssociatedTypes]]) {
        for (position, conformance) in conformances.enumerated() {
            guard written <= Self.longestDeclaration else {
                lines.append(note("\(conformances.count - position) more extensions: this declaration is too long").finished)
                return
            }
            if !lines.isEmpty { lines.append([]) }
            writeExtension(conformance, position < records.count ? records[position] : [])
        }
    }

    private mutating func writeExtension(_ conformance: SwiftMetadataConformance,
                                         _ records: [SwiftMetadataAssociatedTypes]) {
        var header = Line()
        header.keyword("extension")
        header.add(display(entry.name), .name)
        var body: [Line] = []
        if conformance.protocol.name != nil { append([protocolItem(conformance)], to: &header) }
        else { body.append(unnamedProtocol(conformance)) }
        appendWhere(conformance.conditions, to: &header)
        for requirement in conformance.conditions where requirement.text == nil {
            body.append(missing(requirement, "condition"))
        }
        for declined in conformance.declined {
            if ["conditions:", "trailing:", "globalActor:"].contains(where: { declined.begins($0) }) {
                body.append(note("conditions or attributes not read: " + words(declined)))
            }
        }
        if let reason = conformance.globalActor?.declined {
            body.append(note("global actor not read: " + words(reason)))
        }
        block(header, body + aliases(records))
    }

    private mutating func writeExtended() {
        let conformances = sorted(entry.conformances)
        let grouped = records(for: conformances)
        writeExtensions(conformances, grouped)
        let taken = Set(grouped.flatMap { $0 }.map(\.address))
        let left = entry.associatedTypes.filter { !taken.contains($0.address) }
        guard !left.isEmpty || lines.isEmpty else { return }
        if !lines.isEmpty { lines.append([]) }
        var header = Line()
        header.keyword("extension")
        header.add(display(entry.name), .name)
        block(header, aliases(left))
    }

    // MARK: Protocols

    private mutating func writeProtocol(_ item: SwiftMetadataProtocol) {
        var superclasses: [Line] = [], bases: [Line] = [], suppressed: [String] = []
        var isClass = false
        var members: [SMBytes: [Line]] = [:]
        var constraints: [SwiftMetadataRequirement] = []
        var unread: [Line] = []
        var memberNames: [SMBytes: String] = [:]
        for name in item.associatedTypes {
            memberNames[SMBytes("A." + item.name + "." + name)] = name
            memberNames[SMBytes("A." + name)] = name
        }
        for requirement in item.requirementSignature {
            guard requirement.text != nil, let subject = requirement.subject?.text else {
                unread.append(missing(requirement, "requirement"))
                continue
            }
            let member = memberNames[SMBytes(subject)]
            guard subject.isSame("A") || member != nil else {
                constraints.append(requirement)
                continue
            }
            var constraint = Line()
            let kind = SMBytes(requirement.kind ?? "")
            switch kind {
            case "conformance": constraint.runs += typed(requirement.protocol?.name ?? "")
            case "superclass": add(typed(requirement.type?.text ?? ""), to: &constraint)
            case "layout": constraint.add(scope.choice == .full ? "Swift.AnyObject" : "AnyObject", .type)
            case "invertedProtocols": break
            default:
                constraints.append(requirement)
                continue
            }
            let inverted = kind == "invertedProtocols" ? requirement.protocols.map { name in
                scope.choice == .full ? "Swift." + name : name
            } : []
            if let member {
                if inverted.isEmpty { members[SMBytes(member), default: []].append(constraint) }
                for name in inverted {
                    var line = Line()
                    line.add("~")
                    line.add(name, .type)
                    members[SMBytes(member), default: []].append(line)
                }
            } else if kind == "layout" {
                isClass = true
            } else if kind == "superclass" {
                superclasses.append(constraint)
            } else if kind == "conformance" {
                bases.append(constraint)
            } else {
                suppressed += inverted
            }
        }

        var header = Line()
        if entry.isPrivate { header.keyword("private") }
        header.keyword("protocol")
        header.add(display(entry.name), .name)
        var inherited = superclasses
        if isClass || (item.classConstrained && superclasses.isEmpty) {
            var line = Line()
            line.add(scope.choice == .full ? "Swift.AnyObject" : "AnyObject", .type)
            inherited.append(line)
        }
        inherited += bases
        for name in suppressed {
            var line = Line()
            line.add("~")
            line.add(name, .type)
            inherited.append(line)
        }
        append(inherited, to: &header)
        appendWhere(constraints, to: &header)

        var body: [Line] = []
        for declined in item.declined {
            if declined.begins("requirementSignature:") {
                body.append(note("requirement signature not read: " + words(declined)))
            }
            if declined.begins("requirements:") { body.append(note("requirements not read: " + words(declined))) }
            if declined.begins("associatedTypes:") { body.append(note("associated type names not read: " + words(declined))) }
        }
        body += unread
        var defaults: [SMBytes: SwiftMetadataTypeRef] = [:]
        for requirement in item.requirements {
            if let name = requirement.associatedType, let type = requirement.defaultType { defaults[SMBytes(name)] = type }
        }
        for name in item.associatedTypes {
            var line = Line()
            line.keyword("associatedtype")
            line.add(name, .name)
            // A list can hold a name twice. What is said about it is said once.
            for (number, constraint) in (members.removeValue(forKey: SMBytes(name)) ?? []).enumerated() {
                line.add(number == 0 ? ": " : " & ")
                line.runs += constraint.runs
                line.notes += constraint.notes
            }
            if let type = defaults.removeValue(forKey: SMBytes(name)) {
                line.add(" = ")
                if let text = type.text {
                    add(typed(text), to: &line)
                } else {
                    line.add("_")
                    line.notes.append("default not read: " + words(type.declined ?? "nullReference"))
                }
            }
            body.append(line)
        }
        let functions: [SMBytes: String] = [
            "method": "method", "init": "init", "getter": "getter", "setter": "setter",
            "readCoroutine": "read coroutine", "modifyCoroutine": "modify coroutine"
        ]
        for requirement in item.requirements {
            if let reason = requirement.declined {
                body.append(note("[\(requirement.index)] not read: " + words(reason)))
            } else if let kind = requirement.kind, let word = functions[SMBytes(kind)] {
                var parts = [word]
                if requirement.instance { parts.append("instance") }
                if requirement.async { parts.append("async") }
                if requirement.default != nil { parts.append("with a default") }
                body.append(note("[\(requirement.index)] " + parts.joined(separator: ", ")))
            }
        }
        // A conformance or associated type record cannot name a protocol as its type, but none is dropped.
        body += aliases(entry.associatedTypes)
        block(header, body)
        writeExtensions(sorted(entry.conformances), [])
    }

    // MARK: Pieces

    private func words(_ code: String) -> String { SwiftMetadataReason.words(code) }

    private func note(_ text: String) -> Line { Line(notes: [text]) }

    private func missing(_ requirement: SwiftMetadataRequirement, _ noun: String) -> Line {
        let reason = requirement.declined ?? requirement.subject?.declined ?? requirement.type?.declined
            ?? requirement.protocol?.declined ?? "nullReference"
        let subject = requirement.subject?.text.map { " on " + display($0) } ?? ""
        return note("\(noun)\(subject) not read: " + words(reason))
    }

    private func display(_ text: String) -> String {
        SwiftNameStyle.text(text, index: interface.names, scope: scope)
    }

    private func typed(_ text: String) -> [Run] {
        SwiftNameStyle.runs(text, index: interface.names, scope: scope)
    }

    /// Adds a type text, cut after a complete character when it is longer than `longestType`.
    private func add(_ type: [Run], to line: inout Line) {
        guard let longest else { return line.runs += type }
        let count = type.reduce(0) { $0 + $1.text.count }
        guard count > longest else { return line.runs += type }
        var left = max(0, longest)
        for run in type where left > 0 {
            let part = run.text.prefix(left)
            line.add(String(part), run.role)
            left -= part.count
        }
        line.add(" …")
        line.notes.append("\(count) characters")
    }

    private func append(_ items: [Line], to header: inout Line) {
        for (number, item) in items.enumerated() {
            header.add(number == 0 ? ": " : ", ")
            header.runs += item.runs
            header.notes += item.notes
        }
    }

    /// The requirements that have a text. One that gives a type is cut like a type; `S: P` names a protocol.
    private func appendWhere(_ requirements: [SwiftMetadataRequirement], to header: inout Line) {
        for (number, requirement) in requirements.filter({ $0.text != nil }).enumerated() {
            if number == 0 { header.add(" "); header.add("where", .keyword); header.add(" ") }
            else { header.add(", ") }
            let text = typed(requirement.text ?? "")
            let kind = SMBytes(requirement.kind ?? "")
            if kind == "sameType" || kind == "superclass" { add(text, to: &header) }
            else { header.runs += text }
        }
    }

    /// The header, its body four spaces in, and the closing brace; `{}` when there is no body.
    private mutating func block(_ header: Line, _ body: [Line]) {
        let start = lines.count
        defer { written += lines[start...].reduce(0) { $0 + $1.reduce(0) { $0 + $1.text.utf8.count } } }
        var header = header
        guard !body.isEmpty else {
            header.add(" {}")
            lines.append(header.finished)
            return
        }
        header.add(" {")
        lines.append(header.finished)
        for line in body {
            var indented = line
            indented.runs.insert(.init("    ", .plain), at: 0)
            // A comment alone needs no second space in front of it.
            if line.runs.isEmpty, !line.notes.isEmpty {
                lines.append([.init("    ", .plain), .init("// " + line.notes.joined(separator: "; "), .comment)])
            } else {
                lines.append(indented.finished)
            }
        }
        lines.append([.init("}", .plain)])
    }
}
