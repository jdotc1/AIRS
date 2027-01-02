import Foundation

public struct SwiftMetadataRefusal: Error, LocalizedError, Equatable, Sendable {
    public let code: String
    public init(code: String) { self.code = code }
    public var errorDescription: String? {
        switch code {
        case "imageTooLarge": "The image is larger than the reader accepts."
        case "notMachO64": "The data is not a thin 64-bit Mach-O image."
        case "unsupportedCPU": "Only ARM64 images are read."
        case "unsupportedFileType": "Only executables, dynamic libraries and bundles are read."
        case "malformedLoadCommands": "The load commands of the image are malformed."
        case "malformedSegment": "A segment or section of the image is malformed."
        case "encryptedImage": "The image is encrypted, so its metadata cannot be read."
        case "documentLimit": "The metadata is too large to report in one document."
        case "workLimit": "Reading this image would take more work than the reader allows."
        case "invalidDocument": "The data is not a canonical Swift metadata document."
        case "invalidDeclarations": "Expected a bounded, canonical Swift witness declaration document."
        case "declarationImage": "The declarations belong to another image or slice."
        case "ambiguousWitnessTable": "A stored witness slot cannot be assigned to a unique table."
        case "modelMismatch": "The document was not written with the metadata model that this version compares."
        default: "The image was refused (\(code))."
        }
    }
}

/// Why one part of a record could not be read. It never ends the read.
struct SMDeclined: Error, Equatable { let reason: String; init(_ reason: String) { self.reason = reason } }

struct SMSection {
    let segmentName: [UInt8]
    let name: [UInt8]
    let address: UInt64
    let size: UInt64
    let segment: Int
    let flags: UInt32
}

struct SMSegment {
    let name: [UInt8]
    let address: UInt64
    let size: UInt64
    let fileOffset: Int
    let fileSize: UInt64
    /// The file-backed bytes that an address can reach: a range that ends above 2^64 - 1 is not mapped.
    var mappedSize: UInt64 { min(fileSize, .max - address) }
}

struct SMImage {
    /// The mapped part of one segment, for the search by address.
    private struct Part { let address: UInt64, size: UInt64, offset: Int, segment: Int, isLinkedit: Bool }

    let bytes: [UInt8]
    var segments: [SMSegment] = []
    /// By address. They never overlap, because whole segments do not.
    private var parts: [Part] = []
    var sections: [SMSection] = []
    var imageBase: UInt64 = 0
    var fileType: UInt32 = 0
    var architecture = "arm64"
    var uuid: String?
    var platform: Int?
    var minimumOS: String?
    var sdk: String?
    var swiftABI: Int?
    var swiftLanguage: String?
    var fixups: [(offset: Int, size: Int)] = []
    /// Where each `LC_DYLD_INFO` or `LC_DYLD_INFO_ONLY` command is, and how long it is.
    var opcodeCommands: [(at: Int, size: Int)] = []

    static let recordSections = ["__swift5_types", "__swift5_types2", "__swift5_protos", "__swift5_proto",
                                 "__swift5_fieldmd", "__swift5_assocty", "__swift5_builtin"]

    /// File integers; callers have checked the range.
    func u16(file at: Int) -> UInt16 { UInt16(bytes[at]) | UInt16(bytes[at + 1]) << 8 }
    func u32(file at: Int) -> UInt32 { UInt32(u16(file: at)) | UInt32(u16(file: at + 2)) << 16 }
    func u64(file at: Int) -> UInt64 { UInt64(u32(file: at)) | UInt64(u32(file: at + 4)) << 32 }

    init(_ bytes: [UInt8]) throws {
        self.bytes = bytes
        func refuse(_ code: String) -> SwiftMetadataRefusal { .init(code: code) }
        guard bytes.count <= 536_870_912 else { throw refuse("imageTooLarge") }
        guard bytes.count >= 32, u32(file: 0) == 0xfeed_facf else { throw refuse("notMachO64") }
        guard u32(file: 4) == 0x0100_000c else { throw refuse("unsupportedCPU") }
        if u32(file: 8) & 0x00ff_ffff == 2 { architecture = "arm64e" }
        fileType = u32(file: 12)
        guard [2, 6, 8].contains(fileType) else { throw refuse("unsupportedFileType") }

        let commandCount = Int(u32(file: 16)), commandBytes = Int(u32(file: 20))
        let bad = refuse("malformedLoadCommands")
        guard commandBytes <= bytes.count - 32, commandCount <= 16_384 else { throw bad }
        let fixedParts: [UInt32: Int] = [0x19: 72, 0x1b: 24, 0x2c: 24, 0x32: 24, 0x8000_0034: 16]
        let end = 32 + commandBytes
        var offset = 32
        var segmentCommands: [Int] = []
        var encrypted = false
        var sawBuild = false
        for _ in 0..<commandCount {
            guard end - offset >= 8 else { throw bad }
            let command = u32(file: offset), size = Int(u32(file: offset + 4))
            guard size >= 8, size % 8 == 0, size <= end - offset else { throw bad }
            if let fixed = fixedParts[command], size < fixed { throw bad }
            switch command {
            case 0x19:
                let count = Int(u32(file: offset + 64))
                guard (size - 72) % 80 == 0, (size - 72) / 80 == count else { throw bad }
                segmentCommands.append(offset)
            case 0x1b where uuid == nil:
                let hex = (0..<16).map { String(format: "%02X", bytes[offset + 8 + $0]) }
                uuid = [hex[0..<4], hex[4..<6], hex[6..<8], hex[8..<10], hex[10..<16]].map { $0.joined() }.joined(separator: "-")
            case 0x2c:
                if u32(file: offset + 16) != 0 { encrypted = true }
            case 0x32 where !sawBuild:
                sawBuild = true
                platform = Int(u32(file: offset + 8))
                func version(_ value: UInt32) -> String { "\(value >> 16).\(value >> 8 & 0xff).\(value & 0xff)" }
                minimumOS = version(u32(file: offset + 12))
                sdk = version(u32(file: offset + 16))
            case 0x8000_0034:
                fixups.append((Int(u32(file: offset + 8)), Int(u32(file: offset + 12))))
            case 0x22, 0x8000_0022:
                opcodeCommands.append((offset, size))
            default: break
            }
            offset += size
        }
        try readSegments(segmentCommands)
        if encrypted { throw refuse("encryptedImage") }
        readImageInfo()
    }

    private func name16(_ at: Int) -> [UInt8] {
        var result: [UInt8] = []
        for index in 0..<16 { if bytes[at + index] == 0 { break }; result.append(bytes[at + index]) }
        return result
    }

    private mutating func readSegments(_ commands: [Int]) throws {
        let bad = SwiftMetadataRefusal(code: "malformedSegment")
        for offset in commands {
            let address = u64(file: offset + 24), size = u64(file: offset + 32)
            let fileOffset = u64(file: offset + 40), fileSize = u64(file: offset + 48)
            guard fileOffset <= UInt64(bytes.count), fileSize <= UInt64(bytes.count) - fileOffset else { throw bad }
            // An end of exactly 2^64 is allowed.
            guard size == 0 || size - 1 <= UInt64.max - address else { throw bad }
            guard fileSize <= size else { throw bad }
            let index = segments.count
            segments.append(.init(name: name16(offset + 8), address: address, size: size,
                                  fileOffset: Int(fileOffset), fileSize: fileSize))
            for section in 0..<Int(u32(file: offset + 64)) {
                let at = offset + 72 + section * 80
                sections.append(.init(segmentName: segments[index].name, name: name16(at),
                                      address: u64(file: at + 32), size: u64(file: at + 40), segment: index,
                                      flags: u32(file: at + 64)))
            }
        }
        let occupied = segments.filter { $0.size != 0 }.sorted { $0.address < $1.address }
        for (first, second) in zip(occupied, occupied.dropFirst()) where second.address - first.address < first.size {
            throw bad
        }
        let linkedit = Array("__LINKEDIT".utf8)
        parts = segments.enumerated().filter { $0.element.mappedSize != 0 }.map { index, segment in
            Part(address: segment.address, size: segment.mappedSize, offset: segment.fileOffset, segment: index,
                 isLinkedit: segment.name == linkedit)
        }.sorted { $0.address < $1.address }
        let bases = segments.filter { $0.fileOffset == 0 && $0.fileSize != 0 }
        guard bases.count == 1 else { throw bad }
        imageBase = bases[0].address
        var checked = Self.recordSections.compactMap { textSection($0) }
        if let info = sections.first(where: { $0.name == Array("__objc_imageinfo".utf8) }) { checked.append(info) }
        for section in checked {
            let segment = segments[section.segment]
            guard section.address >= segment.address, section.address - segment.address <= segment.fileSize,
                  section.size <= segment.fileSize - (section.address - segment.address),
                  section.size <= .max - section.address else { throw bad }
        }
    }

    private mutating func readImageInfo() {
        guard let info = sections.first(where: { $0.name == Array("__objc_imageinfo".utf8) }), info.size >= 8 else { return }
        let segment = segments[info.segment]
        let at = segment.fileOffset + Int(info.address - segment.address) + 4
        let word = u32(file: at)
        guard word >> 8 & 0xff != 0 else { return }
        swiftABI = Int(word >> 8 & 0xff)
        swiftLanguage = "\(word >> 24).\(word >> 16 & 0xff)"
    }

    /// The first section of this name in a `__TEXT` segment.
    func textSection(_ name: String) -> SMSection? {
        let wanted = Array(name.utf8), text = Array("__TEXT".utf8)
        return sections.first { $0.name == wanted && $0.segmentName == text }
    }

    // MARK: Address access

    private func part(_ address: UInt64) -> Part? {
        var low = 0, high = parts.count
        while low < high {
            let middle = (low + high) / 2
            if parts[middle].address <= address { low = middle + 1 } else { high = middle }
        }
        guard low > 0, address - parts[low - 1].address < parts[low - 1].size, !parts[low - 1].isLinkedit else { return nil }
        return parts[low - 1]
    }

    /// The file range that backs `address`, to the end of its segment's mapped part. It is never empty.
    func region(_ address: UInt64) -> (offset: Int, available: Int)? {
        guard let part = part(address) else { return nil }
        let delta = address - part.address
        return (part.offset + Int(delta), Int(part.size - delta))
    }

    /// The position among the segment commands of the segment that holds a mapped address.
    func segmentIndex(_ address: UInt64) -> Int? { part(address)?.segment }

    func isMapped(_ address: UInt64, _ count: Int) -> Bool {
        if count == 0 { return true }
        guard let region = region(address) else { return false }
        return count <= region.available
    }

    func offset(_ address: UInt64, _ count: Int) throws -> Int {
        guard let region = region(address), count <= region.available else { throw SMDeclined("unmappedAddress") }
        return region.offset
    }

    /// A record, descriptor or slot: alignment is checked before mapping.
    func requireRecord(_ address: UInt64, _ count: Int) throws {
        guard address % 4 == 0 else { throw SMDeclined("misalignedAddress") }
        guard isMapped(address, count) else { throw SMDeclined("unmappedAddress") }
    }

    func byte(_ address: UInt64) throws -> UInt8 { bytes[try offset(address, 1)] }
    func half(_ address: UInt64) throws -> UInt16 { u16(file: try offset(address, 2)) }
    func word(_ address: UInt64) throws -> UInt32 { u32(file: try offset(address, 4)) }
    func quad(_ address: UInt64) throws -> UInt64 { u64(file: try offset(address, 8)) }

    static func add(_ address: UInt64, _ delta: Int64) throws -> UInt64 {
        let (result, overflow) = delta >= 0 ? address.addingReportingOverflow(UInt64(delta))
            : address.subtractingReportingOverflow(delta.magnitude)
        if overflow { throw SMDeclined("unmappedAddress") }
        return result
    }
    static func add(_ address: UInt64, _ delta: Int) throws -> UInt64 { try add(address, Int64(delta)) }

    /// UTF-8 of at most 65,536 bytes that a zero byte ends within the next `room` bytes, or nil.
    func text(file start: Int, room: Int, _ work: inout SMWork) throws -> String? {
        let limit = min(room, 65_537)
        var length = 0
        while length < limit, bytes[start + length] != 0 { length += 1 }
        try work.add(text: length + 1)
        return length < limit ? String(validating: bytes[start..<(start + length)], as: UTF8.self) : nil
    }
}
