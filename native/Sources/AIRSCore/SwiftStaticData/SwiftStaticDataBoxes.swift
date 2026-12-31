/// The metadata of boxes and closure contexts (contract §5.6).
extension SDShapes {
    /// The box metadata at `address`. `descriptors` are the recognized capture descriptors; `allocated` says
    /// that code allocates with the address point.
    func box(at address: UInt64, descriptors: Set<UInt64>, allocated: Bool,
             _ resolver: inout SMResolver) throws -> SDCandidate? {
        guard address % 8 == 0, let place = places.holding(address), !place.inText, place.end - address >= 40,
              image.isMapped(address, 40), try image.quad(address + 16) == 0x400, try image.quad(address + 8) == 0,
              try image.word(address + 28) == 0 else { return nil }
        let first = try image.word(address + 24)
        guard first == 0 || first >= 16, case .local(let destructor)? = try slotTarget(address, &resolver),
              isCode(destructor) else { return nil }
        var result = SDCandidate(address: address, end: address + 40, kind: "boxMetadata")
        result.links.append(.init(offset: 0, role: "destructor", target: destructor, width: 8, form: "absolute"))
        if try image.quad(address + 32) == 0 {
            return allocated ? result : nil
        }
        guard case .local(let descriptor)? = try slotTarget(address + 32, &resolver),
              descriptors.contains(descriptor) else { return nil }
        result.links.append(.init(offset: 32, role: "captureDescriptor", target: descriptor, width: 8,
                                  form: "absolute"))
        return result
    }
}
