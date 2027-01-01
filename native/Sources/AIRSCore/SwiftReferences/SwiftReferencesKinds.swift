import Foundation

/// A kind of record (§2). Each is one file, and one entry of `all`.
struct SRKind: Sendable {
    let name: String
    /// A record of an observed layout is never complete.
    var stated = true
    /// Its length or classes depend on what leads to it: read after every record that can.
    var turn = 0
    /// The kind field of a context descriptor of this kind.
    var contextKind: Int?
    /// The sections of `__TEXT` of which each is one record of this kind.
    var listSections: [String] = []
    /// A section of `__TEXT` whose records of this kind stand one behind another.
    var through: (section: String, padded: Bool)?
    let read: @Sendable (SRReading, SRRecord) throws -> Void

    /// The order of the lists and of the sections read through decides which kind stands at a start (`twoKinds`).
    static let all: [SRKind] = [
        .typeList, .protocolList, .conformanceList, .fieldDescriptor, .associatedTypeDescriptor, .captureDescriptor,
        .builtinDescriptor, .multiPayloadDescriptor, .cString,
        .conformanceDescriptor, .classDescriptor, .structDescriptor, .enumDescriptor, .protocolDescriptor,
        .moduleDescriptor, .extensionDescriptor, .anonymousDescriptor, .opaqueTypeDescriptor, .mangledName,
        .importedName, .witnessTable, .metadataCache, .structMetadata, .enumMetadata, .valueWitnessTable,
        .resilientClassPattern, .genericValuePattern, .genericClassPattern, .metadataExtraData,
        .classMetadata, .metaclass, .classData, .objcMethodList, .objcIvarList, .objcPropertyList, .objcProtocolList,
        .objcProtocol, .objcIvarOffset, .keyPathPattern, .keyPathArgumentWitnesses, .genericEnvironment,
        .asyncFunctionPointer, .coroFunctionPointer
    ]
}
