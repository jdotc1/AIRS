/// A plain sentence or word for every kind, state and reason of the view trees and the static data documents.
/// A code without one is shown as the code; a test fails when a fixture yields one.
enum SwiftReasonWords {
    static func word(_ table: [String: String], _ code: String) -> String { table[code] ?? code }

    // MARK: View trees

    static let treeKinds: [String: String] = [
        "app": "App", "body": "View or scene", "scene": "Scene", "view": "View", "choice": "One of:",
        "foreach": "Repeated for each item", "modifier": "Modifier", "unknown": "Unknown",
        "action": "Button action", "closure": "Content closure", "literal": "Text in the code",
    ]

    static let roles: [String: String] = [
        "body": "body", "content": "content", "label": "label", "icon": "icon", "case": "case",
        "modifier": "modifier", "generic": "given to its view", "literal": "text", "title": "title", "id": "id",
        "arguments": "arguments", "modifiers": "modifiers", "action": "action", "closure": "closure", "scene": "scene", "node": "node",
        "condition": "condition", "count": "count", "entryPoint": "entry point",
    ]

    /// What the header counts unknown places of, by the role the document names.
    static let unknownPlaces: [String: String] = [
        "arguments": "arguments", "modifiers": "modifiers", "node": "views", "scene": "scenes",
        "closure": "closures", "condition": "conditions", "count": "repeat counts", "content": "contents",
        "action": "button actions", "body": "bodies", "label": "labels", "icon": "icons", "case": "cases",
        "entryPoint": "entry points",
    ]

    /// The reason of an `unknown` row.
    static let unknownRows: [String: String] = [
        "notInType": "the type does not say this",
        "notProven": "not proven from the code",
        "unlistedInitializer": "this form of initializer is not one that is read",
        "noBody": "no body is listed for this type",
        "shape": "the body is a shape, which has no content to list",
        "severalRecords": "the image records several bodies for this type",
        "severalApps": "the image has several apps, and which one starts is not recorded",
        "typeErased": "AnyView hides the type of its content",
        "unlistedType": "what this type holds is not known",
        "sharedName": "several types of the image have this name",
        "opaqueArguments": "the other arguments of this modifier are not read",
        "opaqueType": "this type is hidden behind an opaque result",
    ]

    static let declinedBodies: [String: String] = [
        "bodyType": "The type of this body was not read.",
        "typeText": "The name of its type is too long to read.",
        "typeDepth": "Its type is nested too deeply to read.",
        "rowLimit": "It holds more rows than one document takes.",
        "textLimit": "A name in it is longer than the reader accepts.",
        "entryPoint:rowLimit": "Which app starts was left out: the document is full.",
        "code:rowLimit": "What was read from code was left out: the document is full.",
        "code:workLimit": "What was read from code was left out: reading it takes more work than the reader allows.",
        "code:documentLimit": "What was read from code was left out: it is too large for one document.",
    ]

    static func declinedBody(_ code: String) -> String {
        if let sentence = declinedBodies[code] { return sentence }
        if code.hasPrefix("code:") { return "What was read from code was left out (\(code.dropFirst(5)))." }
        return code
    }

    static let sourceUnknown: [String: String] = [
        "functionNotRead": "the function that holds the call could not be followed",
        "flowLimit": "following the function takes more work than the reader allows",
        "notProven": "not proven from the code",
        "notAFunctionField": "what is read is not a stored function of a struct",
    ]

    static let slotUnknown: [String: String] = [
        "sharedTail": "the call is made in a piece of code that several places share",
        "functionNotRead": "the function that holds the call could not be followed",
        "flowLimit": "following the function takes more work than the reader allows",
        "notProven": "not proven from the code",
    ]

    static let captureUnknown: [String: String] = [
        "noCall": "the call is not one the reader follows",
        "indirectBranch": "the function jumps through a register",
        "unreachedCode": "the function holds code that no path reaches",
        "calleeNotRead": "a function it calls could not be read",
        "instructionNotModelled": "an instruction here is not followed",
        "noContext": "the action is given no captured values",
        "resultOfACall": "the captured values are the result of a call",
        "referenceNotABox": "what is kept is a reference that the reader did not see being made",
        "notABoxAllocatedInThisBlock": "the captured values were not made next to the call",
        "storedInAnObject": "they were put into another object first",
        "storedElsewhere": "they were stored elsewhere first",
        "computedWith": "their address was used in a calculation",
        "givenToACall": "they were given to another function first",
        "anotherBox": "the values belong to another closure",
        "changedInTail": "a piece of shared code changes them",
        "typeOfUnknownSizeAtOrBefore": "a size at or before this one is not known",
        "sizeNotKnown": "the size of what is kept is not known",
        "sizeMismatch": "the sizes of the captured types do not add up",
        "writtenTwice": "the value is written twice",
        "partlyWritten": "only part of the value is written",
        "notWritten": "the value is not written here",
        "valueNotKnown": "the value is not known",
        "storeSpansFields": "one write covers more than this value",
        "unusedBytesNotZero": "the bytes do not form a short string",
        "notAString": "the bytes do not form a string",
        "flags": "the string has flags that are not read",
        "count": "the length of the string does not fit its form",
        "notInAConstantSection": "the text is not in a section that stays unchanged",
        "notTerminatedAtCount": "the text does not end where its length says",
        "asciiFlag": "the string's flags do not match its bytes",
        "notUtf8": "the bytes are not valid text",
        "argument": "it is one of the function's own arguments",
    ]

    // MARK: Static data

    static let recordKinds: [String: String] = [
        "typeNameReference": "Reference to a type name", "typeNameCell": "Cache of a type looked up by name",
        "selfNamedTypeCell": "Type cache that holds its own name", "captureDescriptor": "Description of captured values",
        "keyPathPattern": "Key path pattern", "keyPathOnceToken": "Key path setup flag",
        "keyPathArgumentWitnesses": "Functions for key path arguments", "genericEnvironment": "Generic parameters",
        "boxMetadata": "Type data of a box for captured values", "existentialShape": "Shape of a protocol type",
        "nonUniqueExistentialShape": "Shape of a protocol type, not unique",
        "existentialShapeCache": "Cache of a protocol type's shape",
        "objcProtocolReference": "Reference to an Objective-C protocol",
        "conformanceDescriptor": "Protocol conformance", "staticArray": "Array laid out in the image",
        "staticArrayHeader": "Header of an array in the image", "staticObjectHeader": "Header of an object in the image",
        "typeLayout": "Type layout", "jumpTable": "Table of jumps", "asyncFunctionPointer": "Async function pointer",
        "stringLiteral": "String literal", "typeName": "Type name", "metadataSource": "Source of generic type data",
        "selectorReference": "Objective-C selector", "classReference": "Objective-C class",
        "protocolReference": "Objective-C protocol",
    ]

    static let states: [String: String] = ["proven": "Proven", "unknown": "Unknown"]

    /// The few words the header counts unknown records with.
    static let recordReasonNames: [String: String] = [
        "overlap": "overlapping", "cellNotZero": "cache not empty", "lookupsDisagree": "lookups disagree",
        "tableExtent": "table end not proven", "tableUse": "table use not proven", "literalText": "text not proven",
        "lookupReference": "lookup not proven", "pointersNotRead": "pointers not read",
        "notRecognized": "not recognized",
    ]

    static let recordReasons: [String: String] = [
        "overlap": "A record that starts here was dropped because it overlaps another one.",
        "cellNotZero": "Code uses it as a type cache, but it is not eight empty bytes of data.",
        "lookupsDisagree": "The places that look it up do not agree on what it refers to.",
        "tableExtent": "It is used as a table of jumps, and where the table ends is not proven.",
        "tableUse": "It is used as a table of jumps, and that use is not proven.",
        "literalText": "Code uses it as text, and the bytes do not pass as a string literal.",
        "lookupReference": "The type name that code looks up through it is not proven.",
        "pointersNotRead": "The pointers of this image were not read.",
        "notRecognized": "No kind of record that is known fits these bytes.",
    ]

    static let uses: [String: String] = [
        "accessed": "Accessed by instruction", "allocated": "Used to allocate at", "asyncFunction": "Called as an async function at",
        "cell": "Used as a type cache at", "formed": "Formed by instruction", "initialized": "Initialized at",
        "largeString": "Used as a string at", "layout": "Used as a type layout at",
        "literalCall": "Passed as a string literal at", "moved": "Moved by instruction",
        "reference": "Read as a reference at", "table": "Used as a jump table at",
        "selectorStub": "Used by the selector call at", "declaration": "Declares the function reached through",
        "metadata": "Referred to by the metadata word at", "literalSlot": "Referred to by the literal slot at",
        "pointer": "Referred to by the pointer at", "record": "Referred to by the record at",
        "section": "Reached by walking the section from",
    ]

    static let referenceRoles: [String: String] = [
        "name": "name", "captureType": "captured type", "sourceType": "source type", "metadataSource": "source of type data",
        "symbolic": "symbolic reference", "destructor": "destroy function", "captureDescriptor": "captured values",
        "onceToken": "setup flag", "genericEnvironment": "generic parameters", "argumentWitnesses": "argument functions",
        "rootType": "root type", "valueType": "value type", "componentType": "component type",
        "externalArgument": "external argument", "objcKeyPath": "Objective-C key path", "identifier": "identifier",
        "fieldOffset": "field offset", "propertyDescriptor": "property description", "getter": "getter",
        "setter": "setter", "argumentLayout": "argument layout", "argumentInitializer": "argument setup",
        "destroy": "destroy", "copy": "copy", "equals": "equals", "hash": "hash",
        "requirementSubject": "requirement subject", "requirementType": "requirement type",
        "requirementProtocol": "required protocol", "uniqueCache": "unique copy cache",
        "existentialType": "protocol type", "typeExpression": "type expression", "protocolSlot": "protocol slot",
        "protocolName": "protocol name", "protocol": "protocol", "conformingType": "conforming type",
        "witnessTable": "witness table", "retroactiveContext": "declaring module",
        "witnessRequirement": "requirement", "witness": "what satisfies it", "instantiator": "instantiator",
        "privateData": "private data", "globalActor": "global actor", "globalActorConformance": "global actor conformance",
        "metadata": "type data", "referenceCount": "reference count", "element": "element", "case": "jump case",
        "function": "function", "selector": "selector", "class": "class", "metaclass": "metaclass",
    ]

    static let referenceForms: [String: String] = [
        "relative": "relative", "absolute": "absolute", "bind": "imported", "scaled": "scaled",
    ]

    /// Why a reference leads nowhere, or its name could not be read. A code can end in `:` and a number.
    static let referenceDeclined: [String: String] = [
        "unmappedAddress": "it leads outside the image", "misalignedAddress": "its target is not aligned",
        "nullReference": "it is null", "taggedPointer": "the pointer carries tag bits that are not read",
        "slotNotAFixup": "its slot is not a pointer the loader fills in", "boundAddend": "its import adds an offset",
        "importIndex": "its import number is out of range", "importName": "the imported name could not be read",
        "importedSymbolKind": "the imported symbol is of another sort", "symbolicReference": "its symbolic form is not read",
        "absoluteSymbolicReference": "its absolute symbolic form is not read",
        "existentialShape": "the shape of the protocol type is not read", "objcProtocolReference": "the protocol reference is not read",
        "textLimit": "its text is too long", "invalidText": "its text is not valid", "emptyName": "the name is empty",
        "nameNotRead": "the name could not be read", "noPrivateName": "its private name is not recorded",
        "contextChain": "the names it stands in could not be followed", "contextKind": "its kind of context is not read",
        "malformedMangling": "its mangled name is malformed", "invalidMangledByte": "its mangled name holds a byte that is not allowed",
        "mangledNameLimit": "its mangled name is too long", "unsupportedOperator": "its mangled name uses a form that is not read",
        "depthLimit": "it is nested too deeply",
    ]

    static func declinedReference(_ code: String) -> String? {
        referenceDeclined[String(code.prefix { $0 != ":" })]
    }

    static let codeDeclined: [String: String] = [
        "noCode": "the image has no code section that can be read",
        "functionStarts": "the list of function starts is malformed",
        "noFunctionStarts": "the image lists no function starts",
        "workLimit": "reading it takes more work than the reader allows",
        "documentLimit": "it is too large for one document",
        "fixupHeader": "the pointer fixups could not be read", "fixupSegment": "the pointer fixups could not be read",
        "noFixups": "the image records no pointer fixups", "fixupOpcodes": "the pointer fixups could not be read",
        "unsupportedPointerFormat": "its pointer format is not read",
    ]

    /// What starts inside bytes that no record covers.
    static let metadataStarts: [String: String] = [
        "typeDescriptor": "type descriptor", "protocolDescriptor": "protocol descriptor",
        "conformanceDescriptor": "conformance descriptor", "witnessTable": "witness table",
    ]

    static let likelyAssumptions: [String: String] = [
        "calleeKeepsFrame": "a called function leaves this one's stack frame alone",
    ]
}
