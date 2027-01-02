/// The import boundary of the register contract (§5). A symbol alone does not identify
/// a platform call. Check the stub, its slot, the binding and the selected dependency.
enum FRImports {
    private struct Layout {
        var libraries = Set<UInt32>()
        var protection: [UInt32] = []
        var offsets: [UInt64: Int] = [:]
        var sections: [SMSection] = []
        var stubs: [(section: SMSection, width: UInt32)] = []

        init(_ image: SMImage, text: Int) {
            let counted: Set<UInt32> = [0x0c, 0x8000_0018, 0x8000_001f, 0x20, 0x8000_0023]
            var at = 32, ordinal: UInt32 = 0, section = 0
            for _ in 0..<image.u32(file: 16) {
                let cmd = image.u32(file: at), size = Int(image.u32(file: at + 4))
                if counted.contains(cmd) {
                    ordinal += 1
                    if cmd == 0x0c && size >= 24 && ordinal <= 240 {
                        let path = Int(image.u32(file: at + 8))
                        let alternate = image.u32(file: at + 12) == 0x1a74_1800
                        let plain = alternate ? size >= 28 && path == 28 && image.u32(file: at + 24) == 0 : path >= 24
                        if plain, path < size, image.bytes[at + path] != 0,
                           let end = image.bytes[(at + path)..<(at + size)].firstIndex(of: 0),
                           String(validating: image.bytes[(at + path)..<end], as: UTF8.self) != nil {
                            libraries.insert(ordinal)
                        }
                    }
                } else if cmd == 0x19 {
                    let count = Int(image.u32(file: at + 64))
                    if protection.count == text {
                        for i in 0..<count {
                            let value = image.sections[section + i]
                            let entry = at + 72 + 80 * i
                            offsets[value.address] = Int(image.u32(file: entry + 48))
                            sections.append(value)
                            if value.flags & 0xff == 8 {
                                stubs.append((value, image.u32(file: entry + 72)))
                            }
                        }
                    }
                    section += count
                    protection.append(image.u32(file: at + 60))
                }
                at += size
            }
        }

        func fileRange(_ section: SMSection, in image: SMImage) -> Bool {
            guard section.size > 0, section.size <= UInt64(image.bytes.count),
                  image.segmentIndex(section.address) == section.segment,
                  let position = try? image.offset(section.address, Int(section.size)) else { return false }
            return offsets[section.address] == position
        }

        func disjoint(_ section: SMSection) -> Bool {
            let end = section.address + section.size
            return sections.count { other in
                other.size > 0 && other.address < end &&
                    (section.address <= other.address || section.address - other.address < other.size)
            } == 1
        }
    }

    static func read(_ image: SMImage, code: SDCodeReader) throws -> Set<UInt64> {
        guard image.architecture == "arm64", code.declined == nil, image.fixups.count == 1,
              image.opcodeCommands.isEmpty, image.u32(file: 24) & 0x180 == 0x80,
              image.segments.count <= 128, code.dataConfinedToText else { return [] }
        var pointers = SMPointers(image, version: 2, requireCompleteChains: true)
        guard pointers.importsFormat == 1, pointers.formats.allSatisfy({ $0 == 2 || $0 == 6 }),
              let text = image.textSection("__text"),
              image.segments.count(where: { $0.name == Array("__TEXT".utf8) }) == 1,
              image.sections.count(where: { $0.segment == text.segment }) <= 4096 else { return [] }
        let spans = image.segments.filter { $0.fileSize > 0 }.sorted { $0.fileOffset < $1.fileOffset }
        for (a, b) in zip(spans, spans.dropFirst()) where a.fileSize > UInt64(b.fileOffset - a.fileOffset) { return [] }
        let layout = Layout(image, text: text.segment)
        guard layout.stubs.count <= 64, layout.protection[text.segment] == 5, !layout.libraries.isEmpty,
              layout.fileRange(text, in: image) else { return [] }

        var found = Set<UInt64>(), work = SMWork(), count = 0
        for (section, width) in layout.stubs {
            let start = section.address
            guard width == 12, start % 4 == 0, section.size % 12 == 0,
                  layout.fileRange(section, in: image), layout.disjoint(section),
                  start >= code.functionsEnd || start + section.size <= text.address else { continue }
            count += Int(section.size / 12)
            guard count <= 65_536 else { return [] }
            for address in stride(from: start, to: start + section.size, by: 12) {
                guard let slot = code.scratchStubSlot(at: address), slot % 8 == 0,
                      let index = image.segmentIndex(slot), [1, 3].contains(layout.protection[index]),
                      [Array("__DATA".utf8), Array("__DATA_CONST".utf8)].contains(image.segments[index].name),
                      eligible(image, slot, layout.libraries) else { continue }
                do {
                    guard case .symbol(let name) = try pointers.resolve(slot, &work),
                          !["$s", "$S", "_T"].contains(where: { name.utf8.starts(with: $0.utf8) }) else { continue }
                    found.insert(address)
                } catch is SMDeclined {
                    continue
                }
            }
        }
        return found
    }

    /// Format 1 has no table addend. The ninth bit of the selector is the weak flag.
    /// The pointer reader has already checked the header and the bounds of the entire table.
    private static func eligible(_ image: SMImage, _ slot: UInt64, _ libraries: Set<UInt32>) -> Bool {
        guard let raw = try? image.quad(slot), raw >> 63 == 1, raw >> 24 & 0x7ff_ffff == 0 else { return false }
        let (base, size) = image.fixups[0]
        let index = Int(raw & 0xff_ffff)
        guard index < Int(image.u32(file: base + 16)) else { return false }
        let table = base + Int(image.u32(file: base + 8))
        let entry = image.u32(file: table + index * 4)
        guard libraries.contains(entry & 0x1ff) else { return false }
        let name = base + Int(image.u32(file: base + 12)) + Int(entry >> 9)
        return name < base + size && image.bytes[name] != 0 &&
            image.bytes[name..<min(name + 257, base + size)].contains(0)
    }
}
