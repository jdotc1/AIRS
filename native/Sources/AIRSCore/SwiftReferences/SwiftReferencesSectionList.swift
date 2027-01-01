import Foundation

/// §2.8: what the three kinds of section lists share.
enum SRSectionList {
    /// The offsets of the entries; bytes behind the last whole entry are not read.
    static func entries(_ reading: SRReading, _ r: SRRecord) throws -> StrideTo<Int> {
        for section in r.kind.listSections {
            for bounds in reading.textSections(section) where bounds.start == r.address {
                let size = Int(bounds.end - bounds.start)
                try reading.require(bounds.start, size)
                if size % 4 != 0 { try reading.notRead(r, size - size % 4, size % 4) }
                return stride(from: 0, to: size - size % 4, by: 4)
            }
        }
        r.noEnd("section")
        return stride(from: 0, to: 0, by: 4)
    }
}
