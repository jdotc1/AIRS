import Foundation

/// §5. Identifiers here have been checked for bounded, printable ASCII before hashing.
struct SWRequirementKey: Hashable {
    let owner: String
    let requirement: String
}

struct SWDeclaration: Equatable {
    typealias Signature = SwiftWitnessEntries.Signature
    let kind: String
    let signature: Signature?
}

struct SWIndexed {
    let index: Int
    let declaration: SWDeclaration
}

enum SWDeclarations {
    static let maximumBytes = 1_048_576
    static let dataKinds = ["baseProtocol": "Tb", "associatedType": "Tl", "associatedConformance": "Tn"]
    static let callable = ["method", "init", "getter", "setter", "readCoroutine", "modifyCoroutine"]
    static let invalid = SwiftMetadataRefusal(code: "invalidDeclarations")

    static func identifier(_ value: String) -> Bool {
        let bytes = value.utf8
        return !bytes.isEmpty && bytes.count <= 1024 && bytes.allSatisfy { (33...126).contains($0) }
    }

    private static func address(_ value: String) -> Bool {
        guard value.hasPrefix("0x"), let number = UInt64(value.dropFirst(2), radix: 16) else { return false }
        return "0x" + String(number, radix: 16) == value
    }

    private static func item(_ json: SMJSON) throws -> (SWRequirementKey, SWIndexed) {
        let o = try SMObject(json)
        let kind = try o.requiredTerm("kind")
        let key = try SWRequirementKey(owner: o.requiredTerm("protocol"), requirement: o.requiredTerm("declaration"))
        let index = try o.requiredNumber("index")
        guard index < 65_536, identifier(key.owner), identifier(key.requirement),
              case .fields(let fields) = json else { throw invalid }
        if key.owner.hasPrefix("0x") {
            guard address(key.owner), address(key.requirement) else { throw invalid }
        } else {
            guard key.owner.count > 4, key.requirement.count > 4, key.owner.hasPrefix("$s"),
                  key.owner.hasSuffix("Mp"), key.requirement.hasPrefix("$s"),
                  key.requirement.hasSuffix(dataKinds[kind] ?? "Tq") else { throw invalid }
        }
        let signature: SwiftWitnessEntries.Signature?
        if dataKinds[kind] != nil {
            guard fields.count == 4 else { throw invalid }
            signature = nil
        } else {
            guard callable.contains(kind), fields.count == 8, o["parameters"] != nil else { throw invalid }
            let receiver = try o.requiredTerm("receiver")
            let parameters = try o.terms("parameters")
            let result = try o.requiredTerm("result")
            let effects = try o.requiredTerm("effects")
            guard ["instance", "metatype"].contains(receiver), parameters.count <= 6,
                  parameters.allSatisfy({ $0 == "Int" }),
                  ["Int", "Void", "opaqueSelf", "opaqueAssociated"].contains(result),
                  ["sync", "throws", "async", "asyncThrows"].contains(effects) else { throw invalid }
            signature = .init(receiver: receiver, parameters: parameters, result: result, effects: effects)
        }
        return (key, .init(index: index, declaration: .init(kind: kind, signature: signature)))
    }

    static func parse(_ bytes: [UInt8]?, digest: String) throws -> [SWRequirementKey: SWIndexed] {
        guard let bytes else { return [:] }
        guard bytes.count <= maximumBytes else { throw invalid }
        var result: [SWRequirementKey: SWIndexed] = [:]
        let sha: String
        do {
            // M's parser checks ordering, duplicate keys, numeric range and nesting.
            var parser = SMJSON.Parser(bytes)
            let root = try parser.value()
            let o = try SMObject(root)
            guard case .fields(let fields) = root, fields.count == 4,
                  o.holds("kind", "airs.swift-witness-declarations"),
                  try o.requiredNumber("schemaVersion") == 1,
                  case .array(let items)? = o["requirements"], items.count <= 4096 else { throw invalid }
            sha = try o.requiredTerm("sha256")
            guard sha.utf8.count == 64, sha.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) })
            else { throw invalid }
            var seen: [String: Set<Int>] = [:]
            for value in items {
                let (key, indexed) = try item(value)
                guard result[key] == nil, seen[key.owner, default: []].insert(indexed.index).inserted
                else { throw invalid }
                result[key] = indexed
            }
            var canonical: [UInt8] = []
            root.write(into: &canonical)
            canonical.append(10)
            guard canonical == bytes else { throw invalid }
        } catch is SwiftMetadataRefusal {
            throw invalid
        }
        guard sha == digest else { throw SwiftMetadataRefusal(code: "declarationImage") }
        return result
    }
}

extension SwiftWitnessEntries.Signature {
    /// §4. An entry convention describes the arguments available to the implementation.
    func placement(kind: String, calleeAllocated: Bool) -> SwiftWitnessEntries.Incoming? {
        let indirect = result == "opaqueSelf" || result == "opaqueAssociated"
        guard !calleeAllocated, kind == "method" || effects == "sync",
              !indirect || !asynchronous else { return nil }
        switch kind {
        case "method": break
        case "init":
            guard result == "opaqueSelf", receiver == "metatype" else { return nil }
        case "getter":
            guard parameters.isEmpty, result == "Int" || result == "opaqueAssociated" else { return nil }
        case "setter":
            guard parameters.count == 1, result == "Void" else { return nil }
        case "modifyCoroutine":
            guard parameters.isEmpty, result == "Void" else { return nil }
        default: return nil
        }
        let modify = kind == "modifyCoroutine"
        let next = modify ? 1 : parameters.count
        return .init(parameters: parameters.indices.map { "x\($0)" },
                     metadata: "x\(next)", witnessTable: "x\(next + 1)",
                     indirectResult: indirect ? "x8" : nil, error: effects == "throws" ? "x21" : nil,
                     asyncContext: asynchronous ? "x22" : nil, coroutineBuffer: modify ? "x0" : nil)
    }
}
