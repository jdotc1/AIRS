/// Type layouts (contract §5.11).
extension SDShapes {
    /// The layout at `address`, which the calls hand to the runtime.
    func typeLayout(at address: UInt64, calls: Set<UInt64>) -> SDCandidate? {
        guard address % 8 == 0, let place = places.holding(address), place.name == "__TEXT,__const",
              place.end - address >= 24, image.isMapped(address, 24), let size = try? image.quad(address),
              let stride = try? image.quad(address + 8), let flags = try? image.word(address + 16),
              let extra = try? image.word(address + 20), size < 1 << 63, extra <= 0x7fff_ffff else { return nil }
        let mask = UInt64(flags & 0xff)
        guard mask & (mask + 1) == 0, stride == max((size + mask) & ~mask, 1), flags & ~0x03bb_00ff == 0,
              flags & 0x0010_0000 == 0 || flags & 0x0002_0000 != 0 else { return nil }
        var result = SDCandidate(address: address, end: address + 24, kind: "typeLayout")
        result.provenBy = calls.sorted()
        result.size = size
        result.stride = stride
        result.flags = flags
        result.extraInhabitants = Int(extra)
        return result
    }
}
