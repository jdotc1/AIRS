import Foundation

/// What the metadata sections and the metadata document say of the data places (contract §5.3 and §6.3).
enum SDMetadata {
    /// The words of the metadata sections that refer to names.
    static func nameWords(_ image: SMImage, _ work: inout SMWork) throws -> [UInt64] {
        var words: [UInt64] = []
        for name in ["__swift5_fieldmd", "__swift5_assocty", "__swift5_builtin"] {
            guard let section = image.textSection(name), section.address % 4 == 0 else { continue }
            var offset: UInt64 = 0
            while offset < section.size {
                let at = section.address + offset, left = section.size - offset
                try work.add(values: 1)
                if name == "__swift5_builtin" {
                    guard left >= 20 else { break }
                    words.append(at)
                    offset += 20
                    continue
                }
                guard left >= 16 else { break }
                let isFields = name == "__swift5_fieldmd"
                let entrySize: UInt64 = isFields ? 12 : 8
                let stored = isFields ? UInt64(try image.half(at + 10)) : UInt64(try image.word(at + 12))
                let count = UInt64(try image.word(at + (isFields ? 12 : 8)))
                guard stored == entrySize, count * entrySize <= left - 16 else { break }
                try work.add(values: Int(count))
                words += [at, at + 4]
                words += (0..<count).map { at + 16 + $0 * entrySize + 4 }
                offset += 16 + count * entrySize
            }
        }
        return words
    }

    /// The descriptors and witness tables that the metadata document places, ordered by address and kind.
    static func placed(_ document: SwiftMetadataDocument) -> [SwiftStaticData.Start] {
        var starts = Set<SwiftStaticData.Start>()
        for entry in document.types { starts.insert(.init(address: entry.address, kind: "typeDescriptor")) }
        for entry in document.protocols { starts.insert(.init(address: entry.address, kind: "protocolDescriptor")) }
        for entry in document.conformances {
            starts.insert(.init(address: entry.address, kind: "conformanceDescriptor"))
            if let table = entry.witnessTable { starts.insert(.init(address: table, kind: "witnessTable")) }
        }
        return starts.sorted { ($0.address, $0.kind) < ($1.address, $1.kind) }
    }
}
