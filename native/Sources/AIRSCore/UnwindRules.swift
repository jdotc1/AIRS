// Where a caller's registers are, from a compact encoding or a DWARF record.
//
// Both formats give the same result: a frame address (a register plus an offset)
// and, for each register saved in the frame, its offset from that address. A
// register without an entry still holds the caller's value; that is what Apple's
// unwinder assumes, not the generic DWARF default. Registers use DWARF numbers:
// x19 to x30 are 19 to 30, SP is 31, and d8 to d15 are 72 to 79.
//
// This file needs only the standard library, so another project can take it as
// it is, with Tests/AIRSCoreTests/Fixtures/unwind-rules.json. The Python
// counterpart is src/airs/unwind_rules.py.

/// No rule is given. The code is stable; the message is for people.
public struct UnwindRuleRefusal: Error, Equatable, Sendable {
    public enum Code: String, Sendable {
        case noRule = "no_rule"
        case unsupportedMode = "unsupported_mode"
        case unsupportedBits = "unsupported_bits"
        case dwarfReference = "dwarf_reference"
        case malformedTable = "malformed_table"
        case unsupportedTable = "unsupported_table"
        case tableLimit = "table_limit"
        case noRecord = "no_record"
        case overlappingRecords = "overlapping_records"
        case extentMismatch = "extent_mismatch"
        case malformedProgram = "malformed_program"
        case programLimit = "program_limit"
        case noFrameAddress = "no_frame_address"
        case unsupportedRegister = "unsupported_register"
        case unsupportedOpcode = "unsupported_opcode"
        case offsetLimit = "offset_limit"
    }

    public let code: Code
    public let message: String

    init(_ code: Code, _ message: String) {
        self.code = code
        self.message = message
    }
}

public struct UnwindRule: Equatable, Sendable {
    public static let framePointer = 29
    public static let stackPointer = 31

    /// The register that gives the frame address: 29 or 31.
    public var frameRegister: Int
    public var frameOffset: Int64
    /// Offsets from the frame address, by register.
    public var saved: [Int: Int64] = [:]
    /// Registers the record declares lost.
    public var undefined: Set<Int> = []

    // Each pair takes the next sixteen bytes below the frame record, with the
    // lower-numbered register at the higher address.
    private static let pairs: [(bit: UInt32, register: Int)] = [
        (0x001, 19), (0x002, 21), (0x004, 23), (0x008, 25), (0x010, 27),
        (0x100, 72), (0x200, 74), (0x400, 76), (0x800, 78)
    ]

    /// The rule of a frame or frameless compact encoding.
    public static func compact(_ encoding: UInt32) throws(UnwindRuleRefusal) -> UnwindRule {
        // The top four bits are function start, language data and personality.
        let body = encoding & 0x0fff_ffff
        guard body != 0 else { throw UnwindRuleRefusal(.noRule, "The encoding gives no rule") }
        switch body & 0x0f00_0000 {
        case 0x0200_0000:
            guard body & 0xfff == 0 else {
                throw UnwindRuleRefusal(.unsupportedBits, "A frameless encoding has bits outside its stack size")
            }
            return UnwindRule(frameRegister: stackPointer, frameOffset: Int64(body >> 12 & 0xfff) * 16)
        case 0x0400_0000:
            guard body & 0x00ff_f0e0 == 0 else {
                throw UnwindRuleRefusal(.unsupportedBits, "A frame encoding has bits outside its register pairs")
            }
            var rule = UnwindRule(frameRegister: framePointer, frameOffset: 16, saved: [framePointer: -16, 30: -8])
            var offset: Int64 = -24
            for pair in pairs where body & pair.bit != 0 {
                rule.saved[pair.register] = offset
                rule.saved[pair.register + 1] = offset - 8
                offset -= 16
            }
            return rule
        case 0x0300_0000:
            throw UnwindRuleRefusal(.dwarfReference, "The rule is in a DWARF record")
        default:
            throw UnwindRuleRefusal(.unsupportedMode, "The encoding mode is not supported")
        }
    }

    /// The `__eh_frame` offset that a DWARF-mode encoding names.
    public static func dwarfOffset(_ encoding: UInt32) -> Int? {
        encoding & 0x0f00_0000 == 0x0300_0000 ? Int(encoding & 0x00ff_ffff) : nil
    }
}

/// The records of one `__eh_frame` section.
///
/// Record headers are read at once, because an unreadable one hides the extent
/// of the others: any defect there refuses the whole table. A record's program
/// is read when it is selected, so one that is not supported refuses only its
/// record. A common record's program is read once, whatever its length.
public struct UnwindFrameTable: Sendable {
    public struct Row: Equatable, Sendable {
        /// The first address at which the rule holds.
        public let address: UInt64
        public let rule: UnwindRule
    }

    static let maximumSection = 1 << 26
    static let maximumRecords = 1 << 18
    static let maximumRows = 4096
    static let maximumStates = 64
    static let maximumOffset: UInt64 = 1 << 31

    private struct Record {
        let common: Int
        let start: UInt64
        let end: UInt64
        let program: Range<Int>
    }

    private struct Frame: Hashable, Sendable {
        var register: Int
        var offset: Int64
    }

    private struct State: Hashable, Sendable {
        var frame: Frame?
        var saved: [Int: Int64] = [:]
        var undefined: Set<Int> = []
    }

    private struct Reader {
        let bytes: [UInt8]
        var position: Int
        let end: Int
        let code: UnwindRuleRefusal.Code

        var isAtEnd: Bool { position >= end }

        mutating func byte() throws(UnwindRuleRefusal) -> UInt8 {
            guard position < end else { throw UnwindRuleRefusal(code, "The bytes end inside a value") }
            defer { position += 1 }
            return bytes[position]
        }

        mutating func fixed(_ size: Int) throws(UnwindRuleRefusal) -> UInt64 {
            guard size <= end - position else { throw UnwindRuleRefusal(code, "The bytes end inside a value") }
            var value: UInt64 = 0
            for index in 0..<size { value |= UInt64(bytes[position + index]) << UInt64(8 * index) }
            position += size
            return value
        }

        mutating func uleb() throws(UnwindRuleRefusal) -> UInt64 {
            var value: UInt64 = 0
            for index in 0..<10 {
                let byte = try byte()
                if index == 9, byte > 1 { break }
                value |= UInt64(byte & 0x7f) << UInt64(7 * index)
                if byte < 0x80 { return value }
            }
            throw UnwindRuleRefusal(code, "A variable-length number exceeds 64 bits")
        }
    }

    // Version 1, "zR", code alignment 1, data alignment -8, return address in x30,
    // one augmentation byte: 64-bit pointers relative to their own address.
    private static let commonLayout: [UInt8] = [0x01, 0x7a, 0x52, 0x00, 0x01, 0x78, 0x1e, 0x01, 0x10]

    private let bytes: [UInt8]
    private var commons: [Int: Result<State, UnwindRuleRefusal>] = [:]
    private var records: [Int: Record] = [:]
    private var overlapping: Set<Int> = []

    public init(section: [UInt8], address: UInt64) throws(UnwindRuleRefusal) {
        guard section.count <= Self.maximumSection else {
            throw UnwindRuleRefusal(.tableLimit, "The section is too large")
        }
        guard !address.addingReportingOverflow(UInt64(section.count)).overflow else {
            throw UnwindRuleRefusal(.malformedTable, "The section leaves the address space")
        }
        bytes = section
        var reader = Reader(bytes: section, position: 0, end: section.count, code: .malformedTable)
        var count = 0
        while !reader.isAtEnd {
            let offset = reader.position
            let length = try reader.fixed(4)
            if length == 0 {
                guard section[reader.position...].allSatisfy({ $0 == 0 }) else {
                    throw UnwindRuleRefusal(.malformedTable, "Bytes follow the end marker")
                }
                break
            }
            count += 1
            guard count <= Self.maximumRecords else {
                throw UnwindRuleRefusal(.tableLimit, "The section has too many records")
            }
            guard length >= 4, length <= UInt64(reader.end - reader.position) else {
                throw UnwindRuleRefusal(.malformedTable, "A record leaves the section or uses 64-bit DWARF")
            }
            let end = reader.position + Int(length)
            var body = Reader(bytes: section, position: reader.position, end: end, code: .malformedTable)
            reader.position = end
            let pointer = Int(try body.fixed(4))
            if pointer == 0 {
                guard section[body.position..<end].starts(with: Self.commonLayout) else {
                    throw UnwindRuleRefusal(.unsupportedTable, "A common record has another layout")
                }
                commons[offset] = Self.common(body.position + Self.commonLayout.count..<end, in: section)
                continue
            }
            let common = offset + 4 - pointer
            guard commons[common] != nil else {
                throw UnwindRuleRefusal(.malformedTable, "A record names no earlier common record")
            }
            let field = address + UInt64(body.position)
            let displacement = Int64(bitPattern: try body.fixed(8))
            let size = try body.fixed(8)
            let start = displacement < 0 ? field.subtractingReportingOverflow(displacement.magnitude)
                : field.addingReportingOverflow(displacement.magnitude)
            let stop = start.partialValue.addingReportingOverflow(size)
            guard !start.overflow, !stop.overflow, size > 0, start.partialValue % 4 == 0, size % 4 == 0 else {
                throw UnwindRuleRefusal(.malformedTable, "A record has an invalid address range")
            }
            guard try body.uleb() == 0 else {
                throw UnwindRuleRefusal(.unsupportedTable, "A record has augmentation data")
            }
            records[offset] = Record(common: common, start: start.partialValue, end: stop.partialValue,
                                     program: body.position..<end)
        }
        overlapping = Self.overlaps(in: records, commons: commons, of: section)
    }

    private static func common(_ span: Range<Int>, in bytes: [UInt8]) -> Result<State, UnwindRuleRefusal> {
        var state = State()
        do throws(UnwindRuleRefusal) {
            _ = try run(span, in: bytes, state: &state, initial: nil, start: 0, end: 0)
            return .success(state)
        } catch {
            return .failure(error)
        }
    }

    private struct Content: Hashable {
        let start: UInt64
        let end: UInt64
        let common: State?
        let refusal: UnwindRuleRefusal.Code?
        let program: ArraySlice<UInt8>
    }

    private static func overlaps(in records: [Int: Record], commons: [Int: Result<State, UnwindRuleRefusal>],
                                 of bytes: [UInt8]) -> Set<Int> {
        // A linker can leave copies of a record. One with the same range, the same common
        // state and the same program but for its padding says nothing new and is no overlap.
        let repeats = Dictionary(grouping: records.keys) { offset in
            let record = records[offset]!
            let program = bytes[record.program]
            let used = program.lastIndex { $0 != 0 }.map { $0 + 1 } ?? program.startIndex
            var common: State?
            var refusal: UnwindRuleRefusal.Code?
            switch commons[record.common]! {
            case .success(let state): common = state
            case .failure(let error): refusal = error.code
            }
            return Content(start: record.start, end: record.end, common: common, refusal: refusal,
                           program: program[..<used])
        }
        var found: Set<Int> = []
        var furthest: (offsets: [Int], end: UInt64)?
        for (content, offsets) in repeats.sorted(by: {
            ($0.key.start, $0.key.end, $0.value.min()!) < ($1.key.start, $1.key.end, $1.value.min()!)
        }) {
            if let previous = furthest, content.start < previous.end { found.formUnion(previous.offsets + offsets) }
            if content.end > furthest?.end ?? 0 { furthest = (offsets, content.end) }
        }
        return found
    }

    /// Rules by first address, for the record at `offset` covering exactly `start..<end`.
    public func rows(at offset: Int, start: UInt64, end: UInt64) throws(UnwindRuleRefusal) -> [Row] {
        guard let record = records[offset], let common = commons[record.common] else {
            throw UnwindRuleRefusal(.noRecord, "No function record starts at this offset")
        }
        guard !overlapping.contains(offset) else {
            throw UnwindRuleRefusal(.overlappingRecords, "Another record covers part of the same range")
        }
        guard record.start == start, record.end == end else {
            throw UnwindRuleRefusal(.extentMismatch, "The record does not cover exactly this function")
        }
        let initial = try common.get()
        var state = initial
        return try Self.run(record.program, in: bytes, state: &state, initial: initial, start: start, end: end)
    }

    /// The rule in force at an address inside the selected record.
    public static func rule(at address: UInt64, in rows: [Row]) -> UnwindRule? {
        var low = 0, high = rows.count
        while low < high {
            let middle = (low + high) / 2
            if rows[middle].address <= address { low = middle + 1 } else { high = middle }
        }
        return low == 0 ? nil : rows[low - 1].rule
    }

    /// Runs a whole program. `initial` is nil for a common record's own program.
    private static func run(_ span: Range<Int>, in bytes: [UInt8], state: inout State, initial: State?,
                            start: UInt64, end: UInt64) throws(UnwindRuleRefusal) -> [Row] {
        var reader = Reader(bytes: bytes, position: span.lowerBound, end: span.upperBound, code: .malformedProgram)
        var address = start
        var rows: [Row] = []
        var remembered: [State] = []

        func row(_ state: State) throws(UnwindRuleRefusal) -> Row {
            guard let frame = state.frame else {
                throw UnwindRuleRefusal(.noFrameAddress, "No frame address is defined")
            }
            guard rows.count < Self.maximumRows else {
                throw UnwindRuleRefusal(.programLimit, "The record has too many rows")
            }
            return Row(address: address, rule: UnwindRule(frameRegister: frame.register, frameOffset: frame.offset,
                                                          saved: state.saved, undefined: state.undefined))
        }
        func clear(_ number: UInt64, in state: inout State) throws(UnwindRuleRefusal) -> Int {
            guard 19...30 ~= number || 72...79 ~= number else {
                throw UnwindRuleRefusal(.unsupportedRegister, "Register \(number) is not x19 to x30 or d8 to d15")
            }
            state.saved[Int(number)] = nil
            state.undefined.remove(Int(number))
            return Int(number)
        }
        func base(_ number: UInt64) throws(UnwindRuleRefusal) -> Int {
            guard number == 29 || number == 31 else {
                throw UnwindRuleRefusal(.unsupportedRegister, "Register \(number) cannot hold the frame address")
            }
            return Int(number)
        }
        func bounded(_ value: UInt64) throws(UnwindRuleRefusal) -> Int64 {
            guard value <= Self.maximumOffset else {
                throw UnwindRuleRefusal(.offsetLimit, "An offset is too large")
            }
            return Int64(value)
        }

        while !reader.isAtEnd {
            let opcode = try reader.byte()
            let family = opcode & 0xc0, low = UInt64(opcode & 0x3f)
            if initial == nil, family == 0x40 || family == 0xc0 || [2, 3, 4, 6, 10, 11].contains(opcode) {
                throw UnwindRuleRefusal(.malformedProgram, "A common record cannot move or restore")
            }
            switch (family, opcode) {
            case (0x40, _), (0, 2), (0, 3), (0, 4):
                let delta = family == 0x40 ? low : try reader.fixed(1 << Int(opcode - 2))
                guard delta > 0, delta % 4 == 0, delta <= end - address else {
                    throw UnwindRuleRefusal(.malformedProgram, "An advance is empty, unaligned or outside the function")
                }
                rows.append(try row(state))
                address += delta
            case (0x80, _), (0, 5):
                let number = family == 0x80 ? low : try reader.uleb()
                let offset = try reader.uleb()
                let register = try clear(number, in: &state)
                // Checked before scaling, so that the product cannot overflow.
                guard offset <= Self.maximumOffset / 8 else {
                    throw UnwindRuleRefusal(.offsetLimit, "An offset is too large")
                }
                state.saved[register] = -8 * Int64(offset)
            case (0xc0, _), (0, 6):
                let register = try clear(family == 0xc0 ? low : try reader.uleb(), in: &state)
                state.saved[register] = initial?.saved[register]
                if initial?.undefined.contains(register) == true { state.undefined.insert(register) }
            case (0, 0):
                break
            case (0, 7):
                state.undefined.insert(try clear(try reader.uleb(), in: &state))
            case (0, 8):
                _ = try clear(try reader.uleb(), in: &state)
            case (0, 10):
                guard remembered.count < Self.maximumStates else {
                    throw UnwindRuleRefusal(.programLimit, "Too many states are remembered")
                }
                remembered.append(state)
            case (0, 11):
                guard let previous = remembered.popLast() else {
                    throw UnwindRuleRefusal(.malformedProgram, "No state is remembered")
                }
                state = previous
            case (0, 12):
                let number = try reader.uleb(), offset = try reader.uleb()
                state.frame = Frame(register: try base(number), offset: try bounded(offset))
            case (0, 13), (0, 14):
                let value = try reader.uleb()
                guard let frame = state.frame else {
                    throw UnwindRuleRefusal(.noFrameAddress, "No frame address is defined")
                }
                state.frame = opcode == 13 ? Frame(register: try base(value), offset: frame.offset)
                    : Frame(register: frame.register, offset: try bounded(value))
            default:
                throw UnwindRuleRefusal(.unsupportedOpcode, "Opcode \(opcode) is not supported")
            }
        }
        if initial != nil { rows.append(try row(state)) }
        return rows
    }
}
