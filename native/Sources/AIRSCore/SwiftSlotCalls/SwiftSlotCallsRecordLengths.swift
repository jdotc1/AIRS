/// Contract 5.2, condition 3: the length that the counts of a descriptor state, proven or not. It grows part by
/// part, and a word that is needed next and is not mapped ends it. No count is looped over, and sums saturate.
extension SCBuilding {
    /// The first address after the record of this kind at `start`.
    func recordEnd(_ kind: UInt8, _ start: UInt64) -> UInt64 {
        switch kind {
        case SCExtentRecord.type: typeEnd(start)
        case SCExtentRecord.protocolKind: protocolEnd(start)
        default: conformanceEnd(start)
        }
    }

    private func read32(_ at: UInt64) -> UInt32? {
        image.isMapped(at, 4) ? try? image.word(at) : nil
    }

    private func read16(_ at: UInt64) -> UInt16? {
        image.isMapped(at, 2) ? try? image.half(at) : nil
    }

    private func protocolEnd(_ start: UInt64) -> UInt64 {
        guard let flags = read32(start) else { return smStep(start, 1) }
        if flags & 31 != 3 { return smStep(start, 4) }
        var end = smStep(start, 24)
        if flags & 0xff00 != 0 { return end }
        guard let signature = read32(smStep(start, 12)) else { return end }
        end = smStep(end, 12 * Int(signature))
        guard let requirements = read32(smStep(start, 16)) else { return end }
        return smStep(end, 8 * Int(requirements))
    }

    private func conformanceEnd(_ start: UInt64) -> UInt64 {
        var end = smStep(start, 16)
        guard let flags = read32(smStep(start, 12)) else { return end }
        end = smStep(end, (flags & 0x40 != 0 ? 4 : 0) + 12 * Int(flags >> 8 & 0xff) + 8 * Int(flags >> 24))
        if flags & 0x10000 != 0 {
            guard let count = read32(end) else { return end }
            end = smStep(end, 4 + 8 * Int(count))
        }
        return smStep(end, (flags & 0x20000 != 0 ? 12 : 0) + (flags & 0x80000 != 0 ? 8 : 0))
    }

    private func typeEnd(_ start: UInt64) -> UInt64 {
        guard let flags = read32(start) else { return smStep(start, 1) }
        let kind = flags & 31
        if kind < 16 || kind > 18 { return smStep(start, 4) }
        let isClass = kind == 16, generic = flags & 0x80 != 0, bits = flags >> 16
        var end = smStep(start, isClass ? 44 : 28)
        if flags & 0xff00 != 0 { return end }
        if generic {
            // The two pointers in front of the generic context, then its header.
            let header = smStep(end, 8)
            end = header
            guard let parts = read16(smStep(header, 6)), let parameters = read16(header),
                  let requirements = read16(smStep(header, 2)) else { return end }
            end = smStep(smAlign(smStep(header, 8 + Int(parameters))), 12 * Int(requirements))
            if parts & 1 != 0 {
                guard let packs = read16(end) else { return end }
                end = smStep(end, 4 + 8 * Int(packs))
            }
            if parts & 2 != 0 {
                guard let set = read16(end) else { return end }
                end = smStep(end, 2)
                if set & ~3 != 0 { return end }
                var last: UInt16 = 0
                for bit in 0..<2 where set & (1 << bit) != 0 {
                    guard let count = read16(end) else { return end }
                    last = count
                    end = smStep(end, 2)
                }
                end = smStep(smAlign(end), 12 * Int(last))
            }
            if parts & 4 != 0 {
                let at = smAlign(end)
                guard let values = read32(at) else { return end }
                end = smStep(at, 4 + 4 * Int(values))
            }
            if parts & ~7 != 0 { return end }
        }
        // What follows stands at the next multiple of 4. The padding in front of it counts only with a part.
        let padded = generic ? smAlign(end) : end
        let behind = partsEnd(start, flags, padded)
        return behind == padded ? end : behind
    }

    /// The end of the parts of a type descriptor that follow the generic context, from `position`.
    private func partsEnd(_ start: UInt64, _ flags: UInt32, _ position: UInt64) -> UInt64 {
        let isClass = flags & 31 == 16, generic = flags & 0x80 != 0, bits = flags >> 16
        var end = position
        // The superclass of a resilient superclass, then foreign or singleton initialization.
        if isClass && bits & 0x2000 != 0 { end = smStep(end, 4) }
        if bits & 3 == 3 { return end }
        if bits & 2 != 0 { end = smStep(end, 4) }
        if bits & 1 != 0 { end = smStep(end, 12) }
        if isClass {
            if bits & 0x8000 != 0 {
                guard let methods = read32(smStep(end, 4)) else { return end }
                end = smStep(end, 8 + 8 * Int(methods))
            }
            if bits & 0x4000 != 0 {
                guard let overrides = read32(end) else { return end }
                end = smStep(end, 4 + 12 * Int(overrides))
            }
            // The stub of a class with a resilient superclass.
            if bits & 0x2000 != 0 {
                guard let extra = read32(smStep(start, 28)) else { return end }
                if extra & 1 != 0 { end = smStep(end, 4) }
            }
        }
        // The canonical prespecialized metadata.
        if generic && bits & 8 != 0 {
            guard let count = read32(end) else { return end }
            end = smStep(end, 8 + Int(count) * (isClass ? 8 : 4))
        }
        if flags & 0x20 != 0 { end = smStep(end, 2) }
        // The singleton metadata pointer.
        if !generic && bits & 8 != 0 { end = smStep(smAlign(end), 4) }
        if isClass && bits & 0x40 != 0 {
            // The default overrides.
            let at = smAlign(end)
            guard let count = read32(at) else { return end }
            end = smStep(at, 4 + 12 * Int(count))
        }
        return end
    }
}
