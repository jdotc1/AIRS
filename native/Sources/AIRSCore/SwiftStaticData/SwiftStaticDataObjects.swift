/// A pointer slot of the image and what it resolves to, or why it does not (M §4).
struct SDSlot {
    let address: UInt64
    let target: SMSlotTarget?
    let declined: String?

    /// Every pointer slot that the image states, by address.
    static func all(_ resolver: inout SMResolver) throws -> [SDSlot] {
        try resolver.pointers.slots(&resolver.work).sorted().map { address in
            do {
                return SDSlot(address: address, target: try resolver.resolve(address), declined: nil)
            } catch let error as SMDeclined {
                return SDSlot(address: address, target: nil, declined: error.reason)
            }
        }
    }
}

/// Static arrays and objects (contract §5.10).
extension SDShapes {
    /// The bytes of one element with its padding, for the element types that state it.
    private static let strides: [String: UInt64] = [
        "Si": 8, "Su": 8, "Sd": 8, "s5Int64V": 8, "s6UInt64V": 8, "Sf": 4, "s5Int32V": 4, "s6UInt32V": 4,
        "s5Int16V": 2, "s6UInt16V": 2, "Sb": 1, "s4Int8V": 1, "s5UInt8V": 1, "SS": 16, "s12StaticStringV": 24,
    ]

    /// The count at `address`, followed by twice the capacity, which is the count.
    private func arrayCount(_ address: UInt64) -> UInt64? {
        guard let count = try? image.quad(address), let capacity = try? image.quad(address &+ 8),
              count >= 1, capacity >> 1 == count else { return nil }
        return count
    }

    /// Whether `length` bytes from `address` lie mapped in one data place outside `__TEXT`.
    private func holdsData(_ address: UInt64, _ length: UInt64) -> Bool {
        guard let place = places.holding(address), !place.inText, place.end - address >= length,
              length <= UInt64(Int.max) else { return false }
        return image.isMapped(address, Int(length))
    }

    /// The header of an array that is complete in the image, whose metadata slot is `address`.
    func completeArray(at address: UInt64, symbols: [UInt64: String]) -> SDCandidate? {
        guard address % 8 == 0, holdsData(address, 32), symbols[address &+ 8] == "_swiftImmortalRefCount",
              let count = arrayCount(address + 16) else { return nil }
        var result = SDCandidate(address: address, end: address + 32, kind: "staticArrayHeader")
        for (offset, role) in [(UInt64(0), "metadata"), (8, "referenceCount")] {
            result.links.append(.init(offset: offset, role: role, target: nil, symbol: symbols[address + offset],
                                      width: 8, form: "bind"))
        }
        result.provenBy = [address, address + 8]
        result.count = Int(count)
        return result
    }

    /// The object at `object` that the calls initialize; `reference` is what they look up as its class.
    mutating func initializedObject(at object: UInt64, reference: UInt64?, calls: Set<UInt64>, slots: [SDSlot],
                                    symbols: [UInt64: String],
                                    _ resolver: inout SMResolver) throws -> SDCandidate? {
        let start = object &- 8
        guard object % 8 == 0, object >= 8, holdsData(start, 24), isZero(start), isZero(object),
              isZero(object + 8) else { return nil }
        var result = SDCandidate(address: start, end: start + 24, kind: "staticObjectHeader")
        result.provenBy = calls.sorted()
        result.addressPoint = object
        guard let reference, let record = try pair(at: reference, &resolver), record.kind == "typeNameReference",
              let name = record.links.first?.target,
              let element = try arrayElement(name, symbols: symbols, &resolver) else { return result }
        guard let count = arrayCount(object + 16) else { return nil }
        var kind = "staticArrayHeader"
        var end = object + 32
        if let stride = Self.strides[element] {
            let (bytes, overflow) = count.multipliedReportingOverflow(by: stride)
            let (last, beyond) = end.addingReportingOverflow(bytes)
            guard !overflow, !beyond else { return nil }
            kind = "staticArray"
            end = last
            result.stride = stride
            result.element = element
        }
        guard holdsData(start, end - start) else { return nil }
        var array = SDCandidate(address: start, end: end, kind: kind)
        array.provenBy = Set(calls).union([reference]).sorted()
        array.addressPoint = object
        array.count = Int(count)
        array.stride = result.stride
        array.element = result.element
        if kind == "staticArray" {
            var low = 0, high = slots.count
            while low < high {
                let middle = (low + high) / 2
                if slots[middle].address < object + 32 { low = middle + 1 } else { high = middle }
            }
            while low < slots.count, slots[low].address < end {
                guard array.links.count < 2_000_000 else { throw SwiftMetadataRefusal(code: "workLimit") }
                try resolver.work.add(values: 1)
                let slot = slots[low]
                var link = SDLink(offset: slot.address - start, role: "element", target: nil, width: 8,
                                  form: "absolute")
                switch slot.target {
                case .local(let target): link = SDLink(offset: link.offset, role: "element", target: target,
                                                       width: 8, form: "absolute")
                case .symbol(let symbol):
                    link.symbol = symbol
                    link.form = "bind"
                case nil: link.declined = slot.declined
                }
                array.links.append(link)
                low += 1
            }
        }
        return array
    }

    /// The element type of the name at `address` when it is `_ContiguousArrayStorage<T>`: its text as the
    /// table of §5.10 writes it, or nothing that the table has.
    private mutating func arrayElement(_ address: UInt64, symbols: [UInt64: String],
                                       _ resolver: inout SMResolver) throws -> String? {
        guard let length = try nameLength(address, &resolver) else { return nil }
        try resolver.work.add(length)
        let first = try image.offset(address, length)
        var name = image.bytes[first..<(first + length)]

        /// The symbol that a symbolic reference `0x02` at the front of `name` leads to.
        func symbol() -> String? {
            let field = address + UInt64(name.startIndex - first) + 1
            guard name.first == 0x02, name.count >= 5, let word = try? image.word(field) else { return nil }
            return (try? SMImage.add(field, Int(Int32(bitPattern: word)))).flatMap { symbols[$0] }
        }

        let storage = "s23_ContiguousArrayStorageC".utf8
        if name.starts(with: storage) {
            name = name.dropFirst(storage.count)
        } else if symbol() == "$ss23_ContiguousArrayStorageCMn" {
            name = name.dropFirst(5)
        } else {
            return nil
        }
        guard name.count >= 3, name.first == UInt8(ascii: "y"), name.last == UInt8(ascii: "G") else { return nil }
        name = name.dropFirst().dropLast()
        if name.count == 5, let found = symbol(), SMBytes.begins(found, "$ss"), SMBytes.ends(found, "Mn") {
            return String(decoding: found.utf8.dropFirst(2).dropLast(2), as: UTF8.self)
        }
        // A symbolic reference that names no such type leaves a text that the table does not have.
        return String(decoding: name, as: UTF8.self)
    }
}
