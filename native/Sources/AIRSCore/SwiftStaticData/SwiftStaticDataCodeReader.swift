/// What the flow reads from an image: functions, data words and import stubs (contract §3).
struct SDCodeReader {
    private static let lookups: [String: SDStubArguments] = [
        "swift_getTypeByMangledNameInContext": .init(name: 0, length: 1),
        "swift_getTypeByMangledNameInContext2": .init(name: 0, length: 1),
        "swift_getTypeByMangledNameInContextInMetadataState": .init(name: 1, length: 2),
        "swift_getTypeByMangledNameInContextInMetadataState2": .init(name: 1, length: 2),
    ]

    private static let layoutCalls: [String: SDLayoutArguments] = [
        "swift_getTupleTypeLayout2": .registers(1...2),
        "swift_getTupleTypeLayout3": .registers(1...3),
        "swift_initEnumMetadataSingleCase": .registers(2...2),
        "swift_initEnumMetadataSinglePayload": .registers(2...2),
        "swift_initRawStructMetadata": .registers(2...2),
        "swift_initRawStructMetadata2": .registers(2...2),
        "swift_initStructMetadata": .array(low: false),
        "swift_initClassMetadata": .array(low: false),
        "swift_initClassMetadata2": .array(low: false),
        "swift_updateClassMetadata": .array(low: false),
        "swift_updateClassMetadata2": .array(low: false),
        "swift_initEnumMetadataMultiPayload": .array(low: false),
        "swift_getTupleTypeLayout": .array(low: true),
    ]

    private let image: SMImage
    var symbols: [UInt64: String] = [:]
    /// What each pointer slot that resolves in the image resolves to.
    var slotTargets: [UInt64: UInt64] = [:]
    private var initializers = Set<UInt64>()
    private var layouts: [UInt64: SDLayoutArguments] = [:]
    private(set) var declined: String?
    private var starts: [UInt64] = []
    private var codeAddress: UInt64 = 0
    private var codeEnd: UInt64 = 0
    private var codeOffset = 0
    /// One for each whole word of the code; empty without data-in-code entries.
    private var dataWords: [Bool] = []
    private var stubs: [UInt64: SDStubArguments] = [:]
    /// The symbol that each import stub leads to.
    private(set) var stubSymbols: [UInt64: String] = [:]
    /// String literals and selector stubs (static data contract §5.15 and §5.16). The slot calls read the flow
    /// without them.
    var literalUses = true
    /// The tables of the first flow, for the flow with the assumption of §7.1; nil for the first.
    var assuming: Set<UInt64>?
    /// The stubs that lead to a function that allocates an object with the metadata in x0.
    private var allocators = Set<UInt64>()
    private var taskStarts = Set<UInt64>()
    private var taskAllocations = Set<UInt64>()
    private var literalStubs = Set<UInt64>()
    private static let literalInitializer = "$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC"
    private static let allocations: Set<String> = ["swift_allocObject", "swift_initStackObject"]

    init(_ resolver: inout SMResolver) throws {
        image = resolver.image
        let commands = linkeditCommands()
        declined = try readFunctions(commands, &resolver.work)
        if declined == nil {
            try readData(commands.data, &resolver.work)
            try readStubs(&resolver)
        }
    }

    /// Bounded function ranges without resolving stubs or running the static data flow.
    init(functionsIn image: SMImage, maximumWords: Int, maximumFunctions: Int) throws {
        self.image = image
        var work = SMWork()
        let commands = linkeditCommands()
        declined = try readFunctions(commands, &work, maximumWords: maximumWords, maximumFunctions: maximumFunctions)
        if declined == nil { try readData(commands.data, &work) }
    }

    var functionStarts: [UInt64] { declined == nil ? starts : [] }

    /// An aligned whole word, or nil for data in code or an address outside the text section.
    func instructionWord(at address: UInt64) -> UInt32? {
        guard declined == nil, address >= codeAddress, address < codeEnd, codeEnd - address >= 4,
              address.isMultiple(of: 4) else { return nil }
        let offset = Int(address - codeAddress)
        if !dataWords.isEmpty && dataWords[offset / 4] { return nil }
        return image.u32(file: codeOffset + offset)
    }

    mutating func read(_ resolver: inout SMResolver) throws -> SDCode {
        if let declined {
            var code = SDCode()
            code.declined = declined
            return code
        }
        var program = program()
        if literalUses { program.selectorStubs = try selectorStubs(&resolver.work) }
        if let assuming {
            program.assuming = true
            program.knownTables = assuming
        }
        var code = try SDAddressFlow.read(program, &resolver.work)
        code.starts = starts
        code.codeAddress = codeAddress
        code.codeOffset = codeOffset
        code.codeEnd = codeEnd
        code.dataWords = dataWords
        return code
    }

    /// The functions and stubs that the flow reads; no functions when the code is declined.
    func program() -> SDProgram {
        let image = image, starts = declined == nil ? starts : [], dataWords = dataWords
        let codeAddress = codeAddress, codeEnd = codeEnd, codeOffset = codeOffset
        var program = SDProgram(starts: starts, body: { index in
            let start = starts[index], end = index + 1 < starts.count ? starts[index + 1] : codeEnd
            let first = Int(start - codeAddress)
            return SDBody(start: start, count: Int((end - start) / 4),
                          word: { image.u32(file: codeOffset + first + $0 * 4) },
                          isData: { !dataWords.isEmpty && dataWords[first / 4 + $0] })
        }, stubs: stubs, allocators: allocators, initializers: initializers, layouts: layouts, taskStarts: taskStarts,
           taskAllocations: taskAllocations, symbols: symbols)
        program.end = codeEnd
        program.stubNames = stubSymbols
        program.slotTargets = slotTargets
        program.number = { address, width in
            guard image.isMapped(address, width), let at = try? image.offset(address, width) else { return nil }
            var value: UInt64 = 0
            for byte in 0..<width { value |= UInt64(image.bytes[at + byte]) << UInt64(8 * byte) }
            return value
        }
        if literalUses {
            program.literalUses = true
            program.literalStubs = literalStubs
            program.strings = image.literalStrings?.range ?? 0..<0
        }
        return program
    }

    /// Where the last function ends.
    var functionsEnd: UInt64 { codeEnd }

    /// A stub can be considered code only if all nonempty data records stay inside __text.
    var dataConfinedToText: Bool {
        guard let command = linkeditCommands().data else { return true }
        guard let range = contents(command), range.count % 8 == 0 else { return false }
        for at in stride(from: range.lowerBound, to: range.upperBound, by: 8) {
            let length = UInt64(image.u16(file: at + 4))
            guard length > 0 else { continue }
            let (address, overflow) = image.imageBase.addingReportingOverflow(UInt64(image.u32(file: at)))
            if overflow || address < codeAddress || address >= codeEnd || length > codeEnd - address { return false }
        }
        return true
    }

    /// The first command of each kind: where it is and how long it is.
    private func linkeditCommands() -> (functions: (at: Int, size: Int)?, data: (at: Int, size: Int)?) {
        var functions: (at: Int, size: Int)?, data: (at: Int, size: Int)?
        var offset = 32
        // The image has checked every command.
        for _ in 0..<Int(image.u32(file: 16)) {
            let command = image.u32(file: offset), size = Int(image.u32(file: offset + 4))
            if command == 0x26, functions == nil { functions = (offset, size) }
            if command == 0x29, data == nil { data = (offset, size) }
            offset += size
        }
        return (functions, data)
    }

    /// The file range that a command names, or nil.
    private func contents(_ command: (at: Int, size: Int)) -> Range<Int>? {
        guard command.size >= 16 else { return nil }
        let offset = Int(image.u32(file: command.at + 8)), size = Int(image.u32(file: command.at + 12))
        return offset <= image.bytes.count && size <= image.bytes.count - offset ? offset..<(offset + size) : nil
    }

    /// Reads the code and the function starts; the result is why the code is declined.
    private mutating func readFunctions(_ commands: (functions: (at: Int, size: Int)?, data: (at: Int, size: Int)?),
                                        _ work: inout SMWork, maximumWords: Int = .max,
                                        maximumFunctions: Int = .max) throws -> String? {
        guard let text = image.textSection("__text"), text.address % 4 == 0, text.size <= UInt64(image.bytes.count),
              image.isMapped(text.address, Int(text.size)), text.size <= .max - text.address else { return "noCode" }
        guard Int(text.size / 4) <= maximumWords else { throw SwiftMetadataRefusal(code: "workLimit") }
        codeAddress = text.address
        codeEnd = text.address + text.size
        codeOffset = text.size == 0 ? 0 : try image.offset(text.address, Int(text.size))

        var list: Range<Int>?
        if let command = commands.functions {
            guard let range = contents(command) else { return "functionStarts" }
            list = range
        }
        if let command = commands.data, contents(command) == nil { return "functionStarts" }
        guard let list else { return "noFunctionStarts" }

        var address = image.imageBase
        var position = list.lowerBound
        while position < list.upperBound {
            var delta: UInt64 = 0
            var length = 0
            while true {
                guard position < list.upperBound, length < 10 else { return "functionStarts" }
                let byte = image.bytes[position]
                position += 1
                if length == 9 && byte & 0x7e != 0 { return "functionStarts" }
                delta |= UInt64(byte & 0x7f) << UInt64(7 * length)
                length += 1
                if byte & 0x80 == 0 { break }
            }
            try work.add(length)
            if delta == 0 { break }
            let (next, overflow) = address.addingReportingOverflow(delta)
            if overflow { return "functionStarts" }
            address = next
            if address >= codeAddress && address < codeEnd {
                if address % 4 != 0 { return "functionStarts" }
                guard starts.count < maximumFunctions else { throw SwiftMetadataRefusal(code: "workLimit") }
                starts.append(address)
            }
        }
        return starts.isEmpty ? "noFunctionStarts" : nil
    }

    private mutating func readData(_ command: (at: Int, size: Int)?, _ work: inout SMWork) throws {
        guard let command, let list = contents(command), list.count >= 8 else { return }
        let words = Int((codeEnd - codeAddress) / 4)
        dataWords = [Bool](repeating: false, count: words)
        for entry in stride(from: list.lowerBound, to: list.upperBound - 7, by: 8) {
            let (start, overflow) = image.imageBase.addingReportingOverflow(UInt64(image.u32(file: entry)))
            let length = UInt64(image.u16(file: entry + 4))
            try work.add(8)
            guard !overflow, length != 0, start < codeEnd else { continue }
            let end = start > .max - length ? .max : start + length
            guard end > codeAddress else { continue }
            let first = Int((max(start, codeAddress) - codeAddress) / 4)
            let last = Int((min(end, codeEnd) - codeAddress - 1) / 4)
            try work.add(last - first + 1)
            for word in first..<max(first, min(last + 1, words)) { dataWords[word] = true }
        }
    }

    // MARK: Selector stubs

    /// The entries of `__objc_stubs` that send `objc_msgSend`, each with the slot that X1 is loaded from.
    private func selectorStubs(_ work: inout SMWork) throws -> [UInt64: UInt64] {
        guard let section = image.textSection("__objc_stubs"), section.size <= UInt64(image.bytes.count),
              section.size <= .max - section.address, image.isMapped(section.address, Int(section.size)),
              section.size >= 12 else { return [:] }
        let first = try image.offset(section.address, Int(section.size))
        var found: [UInt64: UInt64] = [:]
        for size in [12, 32] {
            for start in stride(from: 0, through: Int(section.size) - size, by: size) {
                try work.add(size)
                let address = section.address + UInt64(start)
                if let slot = selectorSlot(first + start, address, size) { found[address] = slot }
            }
        }
        return found
    }

    /// The slot of the selector when the `size` bytes at `at` are a selector stub.
    private func selectorSlot(_ at: Int, _ address: UInt64, _ size: Int) -> UInt64? {
        func word(_ index: Int) -> UInt32 { image.u32(file: at + 4 * index) }
        /// The page that an `ADRP` of this register gives.
        func page(_ index: Int, _ register: UInt32) -> UInt64? {
            let value = word(index)
            guard value & 0x9f00_001f == 0x9000_0000 | register else { return nil }
            return ARM64Effect.decode(value, at: address &+ UInt64(4 * index))?.value
        }
        /// The offset of an 8-byte `LDR` with an unsigned offset between these registers.
        func load(_ index: Int, _ target: UInt32, _ base: UInt32) -> UInt64? {
            let value = word(index)
            guard value & 0xffc0_03ff == 0xf940_0000 | base << 5 | target else { return nil }
            return UInt64(value >> 10 & 0xfff) * 8
        }
        guard let selectors = page(0, 1), let offset = load(1, 1, 1) else { return nil }
        let selector = selectors &+ offset
        if size == 12 {
            let branch = word(2)
            guard branch & 0xfc00_0000 == 0x1400_0000 else { return nil }
            let target = address &+ 8 &+ UInt64(bitPattern: Int64(Int32(bitPattern: branch << 6) >> 6) * 4)
            return stubSymbols[target] == "objc_msgSend" ? selector : nil
        }
        let slot: UInt64
        if let messages = page(2, 16), let offset = load(3, 16, 16), word(4) == 0xd61f_0200,
           (5..<8).allSatisfy({ word($0) == 0xd420_0020 }) {
            slot = messages &+ offset
        } else if let messages = page(2, 17), word(3) & 0xffc0_03ff == 0x9100_0231, word(4) == 0xf940_0230,
                  word(5) == 0xd71f_0a11, word(6) == 0xd420_0020, word(7) == 0xd420_0020 {
            slot = messages &+ UInt64(word(3) >> 10 & 0xfff)
        } else {
            return nil
        }
        return symbols[slot] == "objc_msgSend" ? selector : nil
    }

    // MARK: Import stubs

    private mutating func readStubs(_ resolver: inout SMResolver) throws {
        var offset = 32
        var ordinal = 0
        let text = Array("__TEXT".utf8)
        // The first section that holds an address decides about it.
        var earlier: [SMSection] = []
        for _ in 0..<Int(image.u32(file: 16)) {
            let size = Int(image.u32(file: offset + 4))
            if image.u32(file: offset) == 0x19 {
                for number in 0..<Int(image.u32(file: offset + 64)) {
                    let section = image.sections[ordinal]
                    ordinal += 1
                    let stride = Int(image.u32(file: offset + 72 + number * 80 + 72))
                    if section.flags & 0xff == 8, section.segmentName == text {
                        if stride == 12 || stride == 16 {
                            try readStubs(section, stride: stride, behind: earlier, &resolver)
                        }
                        earlier.append(section)
                    }
                }
            }
            offset += size
        }
    }

    private mutating func readStubs(_ section: SMSection, stride: Int, behind earlier: [SMSection],
                                    _ resolver: inout SMResolver) throws {
        guard let region = image.region(section.address) else { return }
        let length = Int(min(section.size, UInt64(region.available)))
        for index in 0..<(length / stride) {
            try resolver.work.add(16 + earlier.count)
            let address = section.address + UInt64(index * stride)
            if earlier.contains(where: { address >= $0.address && address - $0.address < $0.size }) { continue }
            guard address % 4 == 0, let slot = stubSlot(region.offset + index * stride, address, stride) else { continue }
            do {
                if case .symbol(let name) = try resolver.resolve(slot) {
                    stubSymbols[address] = name
                    if let arguments = Self.lookups[name] { stubs[address] = arguments }
                    if Self.allocations.contains(name) { allocators.insert(address) }
                    if name == "swift_initStaticObject" { initializers.insert(address) }
                    if name == "swift_task_create" || name == "swift_asyncLet_begin" { taskStarts.insert(address) }
                    if name == "swift_task_alloc" { taskAllocations.insert(address) }
                    if name == Self.literalInitializer { literalStubs.insert(address) }
                    if let arguments = Self.layoutCalls[name] { layouts[address] = arguments }
                }
            } catch is SMDeclined {
                continue
            }
        }
    }

    /// The 12-byte form with only interprocedural scratch registers and no address wrap.
    func scratchStubSlot(at address: UInt64) -> UInt64? {
        guard let at = try? image.offset(address, 12), let slot = stubSlot(at, address, 12),
              abs(Int128(slot) - Int128(address)) <= 0x1_0000_8000 else { return nil }
        let first = image.u32(file: at)
        if first != 0xd503_201f {
            guard first & 31 == 16 || first & 31 == 17,
                  let page = ARM64Effect.decode(first, at: address)?.value,
                  abs(Int128(page) - Int128(address)) <= 0x1_0000_1000 else { return nil }
        }
        return slot
    }

    /// The pointer slot that the words of a stub name (contract §3.2).
    private func stubSlot(_ at: Int, _ address: UInt64, _ stride: Int) -> UInt64? {
        let first = image.u32(file: at), second = image.u32(file: at + 4), third = image.u32(file: at + 8)
        let a = first & 31
        // `NOP`, `LDR X16` of a literal, `BR X16`.
        if stride == 12, first == 0xd503_201f {
            guard second & 0xff00_001f == 0x5800_0010, third == 0xd61f_0200 else { return nil }
            return address &+ 4 &+ UInt64(bitPattern: Int64(Int32(bitPattern: second << 8) >> 13) * 4)
        }
        guard first & 0x9f00_0000 == 0x9000_0000, a != 31,
              let page = ARM64Effect.decode(first, at: address)?.value else { return nil }
        if stride == 12 {
            return second & 0xffc0_03ff == 0xf940_0000 | a << 5 | 16 && third == 0xd61f_0200
                ? page &+ UInt64(second >> 10 & 0xfff) * 8 : nil
        }
        guard second & 0xff80_03ff == 0x9100_0000 | a << 5 | a,
              third == 0xf940_0000 | a << 5 | 16, image.u32(file: at + 12) == 0xd71f_0a00 | a else { return nil }
        return page &+ UInt64(second >> 10 & 0xfff) << (second >> 22 & 1 != 0 ? 12 : 0)
    }
}
