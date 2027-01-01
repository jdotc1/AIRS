import Foundation

/// How an address is reached (contract §4.5 and §6.1). The raw value is what the document writes.
enum SDUse: String, CaseIterable, Sendable {
    case accessed, allocated, asyncFunction, cell, declaration, formed, initialized, largeString, layout, literalCall,
        literalSlot, metadata, moved, pointer, record, reference, section, selectorStub, table
}

/// What the code of an image says about its addresses. A fact holds on at least one path.
struct SDCode: Equatable, Sendable {
    /// A call of one of `SDProgram.watched`: the stub, the function that holds the call and x0 to x7 there.
    struct Watched: Equatable, Sendable {
        let target, function: UInt64
        let registers: [SDValue]
    }
    /// By the address of the call.
    var watched: [UInt64: Watched] = [:]
    /// A watched call that the flow reaches through functions that the call at `site` goes into (view trees §8.8).
    struct Place: Hashable, Sendable { let site, inner: UInt64 }
    var placed: [Place: Watched] = [:]
    /// One use of `address`: by the instruction at `from`, in `register`.
    struct Use: Hashable, Sendable {
        let address: UInt64
        let by: SDUse
        let from: UInt64
        /// nil for a literal load.
        let register: UInt8?
    }

    /// The call at `site` looks up the type that the record at `reference` names and keeps it at `cell`.
    struct Lookup: Hashable, Sendable {
        let site: UInt64
        let cell: UInt64
        let reference: UInt64
    }

    /// What one use of the text at `address` says about it (§5.15); nil where it says nothing.
    struct Literal: Hashable, Sendable {
        let address: UInt64
        let count: UInt64?
        let ascii: Bool?
    }

    /// The call at `from` hands the runtime, in `register`, the layout of the table that `slot` binds.
    struct ImportedLayout: Hashable, Sendable {
        let from: UInt64
        let register: Int
        let slot: UInt64
    }

    /// One table branch (§4.6): the `BR` at `branch` reads how far to jump from the table at `table`.
    struct TableBranch: Hashable, Sendable {
        let table, branch, anchor: UInt64
        let width: Int
        let signed: Bool
        let shift: Int
        /// nil when the table is neither clamped nor checked.
        let entries: Int?
        let clamped: Bool
        /// The function that holds the branch.
        let function, functionEnd: UInt64
        /// The function carries nothing, and an earlier reading of it saw the table (§4.4).
        var lost = false
    }

    var tables = Set<TableBranch>()
    /// The tables that the flow read, and whether it asked for a call that loses less under the assumption of §7.1.
    var knownTables = Set<UInt64>()
    var differs = false
    /// The starts of the functions, ascending; and one for each word of the code from `codeAddress`, empty
    /// without data-in-code entries.
    var starts: [UInt64] = []
    var codeAddress: UInt64 = 0
    var codeOffset = 0
    var codeEnd: UInt64 = 0
    var dataWords: [Bool] = []
    /// Lookups are in here, too, as `cell` and `reference`.
    var uses = Set<Use>()
    var lookups = Set<Lookup>()
    var imported = Set<ImportedLayout>()
    /// What the calls of the literal initializer say.
    var literals = Set<Literal>()
    /// The reference of each initialized static object that has one.
    var references: [UInt64: UInt64] = [:]
    var functions = 0
    var words = 0
    var data = 0
    var refused = 0
    var lookupFunctions = 0
    /// Why no instruction was read.
    var declined: String?

    /// Reads every function of the image. The resolver gives the image, its pointer slots and the work limit.
    /// With `assuming`, the flow of §7.1: the tables that the first flow read.
    static func read(_ resolver: inout SMResolver, symbols: [UInt64: String],
                     slotTargets: [UInt64: UInt64], assuming: Set<UInt64>? = nil) throws -> SDCode {
        var program: SDProgram?
        return try read(&resolver, symbols: symbols, slotTargets: slotTargets, assuming: assuming, keeping: &program)
    }

    /// The same, which also keeps what the flow read, for the walk of instantiation functions (§5.9); nil when the
    /// code is declined.
    static func read(_ resolver: inout SMResolver, symbols: [UInt64: String], slotTargets: [UInt64: UInt64],
                     assuming: Set<UInt64>?, keeping program: inout SDProgram?) throws -> SDCode {
        var reader = try SDCodeReader(&resolver)
        reader.symbols = symbols
        reader.slotTargets = slotTargets
        reader.assuming = assuming
        let code = try reader.read(&resolver)
        program = code.declined == nil ? reader.program() : nil
        return code
    }
}
