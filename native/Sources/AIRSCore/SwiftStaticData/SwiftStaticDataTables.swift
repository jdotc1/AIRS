import Foundation

/// An async record that the function map gives, with the word or the slot through which its entry reaches it.
struct SDAsyncRecord {
    let record, from: UInt64

    /// Of each method, override, witness and default whose declaration is `async` and not callee-allocated.
    static func all(_ map: SwiftFunctionMap) -> [SDAsyncRecord] {
        var found: [SDAsyncRecord] = []
        func add(_ async: Bool, _ calleeAllocated: Bool, _ function: SwiftFunctionMap.Function, _ from: UInt64) {
            if async, !calleeAllocated, let record = function.asyncRecord {
                found.append(.init(record: record, from: from))
            }
        }
        for type in map.types {
            for entry in type.methods { add(entry.async, entry.calleeAllocated, entry.function, entry.address &+ 4) }
            for entry in type.overrides { add(entry.async, entry.calleeAllocated, entry.function, entry.address &+ 8) }
        }
        for item in map.protocols {
            for entry in item.defaults { add(entry.async, entry.calleeAllocated, entry.function, entry.address &+ 4) }
        }
        for item in map.conformances {
            for entry in item.witnesses { add(entry.async, entry.calleeAllocated, entry.function, entry.address) }
            for entry in item.resilientWitnesses {
                add(entry.async, entry.calleeAllocated, entry.function, entry.address &+ 4)
            }
        }
        return found
    }
}

/// Jump tables (contract §5.12) and async function pointers (§5.13).
extension SDShapes {
    /// The table of `count` entries that `branch` reads, when its place, its count and its entries are as
    /// stated. Whether its end holds, and whether a branch leads into a table in the code, is for the caller
    /// to see. `inCode` says that the table lies inside its own function. Each entry that is looked at is a
    /// unit of work.
    func jumpTable(_ branch: SDCode.TableBranch, count: Int, inCode: Bool, code: SDCode,
                   _ work: inout SMWork) throws -> SDCandidate? {
        let table = branch.table, width = branch.width
        guard count >= 1, count <= 4096, table % UInt64(width) == 0 else { return nil }
        let bytes = count * width
        if inCode {
            guard table >= branch.function, table < branch.functionEnd,
                  branch.functionEnd - table >= UInt64(bytes) else { return nil }
        } else if let place = places.holding(table) {
            guard place.inText, place.end - table >= UInt64(bytes) else { return nil }
        }
        guard image.isMapped(table, bytes), let start = try? image.offset(table, bytes) else { return nil }
        var result = SDCandidate(address: table, end: table + UInt64(count * width), kind: "jumpTable")
        for index in 0..<count {
            try work.add(1)
            var value: UInt64 = 0
            for byte in 0..<width { value |= UInt64(image.bytes[start + index * width + byte]) << UInt64(8 * byte) }
            if branch.signed {
                let spare = UInt64(64 - 8 * width)
                value = UInt64(bitPattern: Int64(bitPattern: value << spare) >> Int64(spare))
            }
            let target = branch.anchor &+ value << UInt64(branch.shift)
            guard target % 4 == 0, target >= branch.function, target < branch.functionEnd,
                  target < table || target >= result.end else { return nil }
            let word = (target - code.codeAddress) / 4
            if !code.dataWords.isEmpty, word >= UInt64(code.dataWords.count) || code.dataWords[Int(word)] {
                return nil
            }
            var link = SDLink(offset: UInt64(index * width), role: "case", target: target)
            link.width = width
            link.form = "scaled"
            link.targetKind = "code"
            result.links.append(link)
        }
        result.count = count
        result.stride = UInt64(width)
        result.anchor = branch.anchor
        result.shift = branch.shift
        result.signed = branch.signed
        return result
    }

    /// The last entry is not 0, and fewer than 16 bytes, all 0, lie between the table and the next reached
    /// address in its place, or the end of the place.
    func isConfirmedEnd(table: UInt64, end: UInt64, width: UInt64, next: UInt64?) -> Bool {
        // A table without entries has no last entry.
        guard end > table, let place = places.holding(table) else { return false }
        let limit = min(next ?? place.end, place.end)
        guard limit >= end, limit - end < 16,
              (0..<width).contains(where: { (try? image.byte(end - width + $0)).map { $0 != 0 } == true })
        else { return false }
        return (end..<limit).allSatisfy { image.isMapped($0, 1) && (try? image.byte($0)) == 0 }
    }

    /// The eight bytes at `address`: a function and the size of its context.
    func asyncFunctionPointer(at address: UInt64, starts: [UInt64], provenBy: Set<UInt64>) -> SDCandidate? {
        guard address % 4 == 0, let place = places.holding(address), place.name == "__TEXT,__const",
              place.end - address >= 8, image.isMapped(address, 8), let function = direct(address),
              let size = try? image.word(address + 4), size % 16 == 0, size >= 16, size < 1 << 31 else { return nil }
        var low = 0, high = starts.count
        while low < high {
            let middle = (low + high) / 2
            if starts[middle] < function { low = middle + 1 } else { high = middle }
        }
        guard low < starts.count, starts[low] == function else { return nil }
        var result = SDCandidate(address: address, end: address + 8, kind: "asyncFunctionPointer")
        var link = SDLink(offset: 0, role: "function", target: function)
        link.targetKind = "code"
        result.links.append(link)
        result.contextSize = Int(size)
        result.provenBy = provenBy.sorted()
        return result
    }
}
