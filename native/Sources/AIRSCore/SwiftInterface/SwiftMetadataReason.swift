import Foundation

/// The reason codes of an `airs.swift-metadata` document and of a refusal, in plain words.
/// A code this list does not know is returned as it is.
public enum SwiftMetadataReason {
    public static func words(_ code: String) -> String {
        var bytes = code.utf8[...]
        func text(_ part: Substring.UTF8View) -> String { String(decoding: part, as: UTF8.self) }
        // A part, or the reference that failed, stands in front of the reason itself.
        while let colon = bytes.firstIndex(of: 0x3A), prefixes.contains(SMBytes(text(bytes[..<colon]))) {
            bytes = bytes[bytes.index(after: colon)...]
        }
        let code = text(bytes)
        if let phrase = phrases[SMBytes(code)] { return phrase }
        guard let colon = bytes.firstIndex(of: 0x3A) else { return code }
        let detail = text(bytes[bytes.index(after: colon)...])
        switch SMBytes(text(bytes[..<colon])) {
        case "contextKind": return "a context of an unexpected kind (\(detail))"
        case "fixupFormat": return "a pointer format AIRS does not read (\(detail))"
        case "requirementKind": return "a requirement of a kind AIRS does not know (\(detail))"
        case "symbolicReference": return "a reference of a kind AIRS does not know (\(detail))"
        case "typeReferenceKind": return "a type given in a form AIRS does not know (\(detail))"
        case "unsupportedOperator": return "written in a form AIRS does not know (\(detail))"
        default: return code
        }
    }

    /// One line for each reason in words with its number, the largest first.
    public static func counted(_ codes: [String: Int]) -> [String] {
        var reasons: [SMBytes: Int] = [:]
        for (code, number) in codes { reasons[SMBytes(words(code)), default: 0] += number }
        return reasons.sorted { $0.value != $1.value ? $0.value > $1.value : $0.key < $1.key }
            .map { "\($0.value) × \($0.key.string)" }
    }

    private static let prefixes: Set<SMBytes> = [
        "accessor", "associatedTypes", "conditions", "declined", "generic", "globalActor", "reference",
        "requirementSignature", "requirements", "trailing", "witnessTable", "witnesses"
    ]

    private static let phrases: [SMBytes: String] = [
        // The image as a whole
        "imageTooLarge": "the file is larger than AIRS reads",
        "notMachO64": "not a 64-bit Mach-O image",
        "unsupportedCPU": "built for a processor AIRS does not read",
        "unsupportedFileType": "not an executable, library or bundle",
        "malformedLoadCommands": "the load commands are damaged",
        "malformedSegment": "the segments are damaged",
        "encryptedImage": "the image is encrypted",
        "documentLimit": "more than one document may hold",
        "workLimit": "more work than AIRS does for one image",
        "invalidDocument": "not a metadata document",
        // Records and addresses
        "unmappedAddress": "points outside the image",
        "misalignedAddress": "stored at an address that is not aligned",
        "partialRecord": "cut off before its end",
        "recordSize": "records of an unexpected size",
        "duplicateRecord": "listed before",
        "nullReference": "empty in the image",
        // Pointer slots
        "noChainedFixups": "the image has no chained fixups to resolve the pointer",
        "fixupHeader": "the fixup information is damaged",
        "fixupSegment": "the fixup information for this segment is damaged",
        "fixupOpcodes": "the fixup information in the older format is damaged",
        "noFixups": "the image has no fixup information",
        "slotNotAFixup": "a pointer the loader does not fill in",
        "taggedPointer": "a tagged pointer",
        "importIndex": "names an import that does not exist",
        "importName": "the name of the import cannot be read",
        "boundAddend": "an offset from an imported symbol",
        // Text and mangled names
        "invalidText": "not readable text",
        "absoluteSymbolicReference": "uses an absolute reference, which AIRS does not read",
        "invalidMangledByte": "holds a byte that no mangled name has",
        "mangledNameLimit": "a mangled name longer than AIRS reads",
        "textLimit": "a name longer than AIRS writes",
        // Contexts
        "contextFlags": "a context with flags AIRS does not know",
        "emptyName": "a name that is empty",
        "extendedType": "the extended type cannot be named",
        "contextChain": "the chain of enclosing declarations is broken",
        "anonymousScope": "the image does not say whether generic parameters belong to it or to a function around it",
        "outerCount": "the number of generic parameters around it is not known",
        "importedContext": "declared in another image",
        "noMangledName": "the image does not store its mangled name",
        "nameNotRead": "a mangled name that AIRS does not read as a type",
        "symbolicReference": "a mangled name that holds a reference",
        "noPrivateName": "not named as a private declaration",
        // Types and generic signatures
        "typeRecordKind": "a type record of an unknown kind",
        "importedTypeRecord": "a type record that points to another image",
        "unrecognizedFlags": "has flags AIRS does not know",
        "genericParameter": "the generic parameters do not agree",
        "invertedProtocols": "a set of suppressed protocols AIRS does not know",
        "genericFlags": "a generic signature with flags AIRS does not know",
        "requirementFlags": "a requirement with flags AIRS does not know",
        "sameConformance": "a same-conformance requirement, which AIRS does not read",
        "layoutKind": "a layout constraint AIRS does not know",
        "objcProtocolReference": "an Objective-C protocol that cannot be read",
        "prespecialized": "prespecialized metadata, which AIRS does not read",
        "fieldKind": "a field description of the wrong kind",
        "fieldRecordSize": "field records of an unexpected size",
        "fieldCount": "the number of fields does not agree with the type",
        "fieldFlags": "a field with flags AIRS does not know",
        "associatedTypeNames": "the associated type names do not agree with the requirements",
        // Type references
        "accessorReference": "found by a function at run time, which AIRS does not run",
        "existentialShape": "an existential type in a form AIRS does not read",
        "importedSymbolKind": "an imported symbol of an unexpected kind",
        "malformedMangling": "a damaged mangled name",
        "depthLimit": "nested too deeply",
        "genericArguments": "more generic arguments than the type has levels",
        // Protocols, conformances and layouts
        "protocolRecordBit": "a protocol record with a bit AIRS does not know",
        "importedProtocolRecord": "a protocol record that points to another image",
        "builtinFlags": "a size record with flags AIRS does not know"
    ]
}
