import Foundation

/// §2.13: whether a chain of superclass words leads to another image. Each point is walked once.
struct SRSuperclasses {
    /// What the superclass word of a point holds.
    enum Word {
        case nothing
        case symbol(String)
        /// A point of this image, or an address of nothing.
        case point(SRAddress, mapped: Bool)
    }

    private var known: [SRAddress: Bool] = [:]
    private(set) var steps = 0
    private var work = SMWork()

    /// SwiftObject does not count: the header that it adds to an object is part of the ABI.
    mutating func isForeign(_ start: SRAddress, word: (SRAddress) -> Word) throws -> Bool {
        var passed: Set<SRAddress> = []
        var point = start, answer = false  // a chain that ends or loops
        walk: while !passed.contains(point) {
            if let found = known[point] {
                answer = found
                break
            }
            try Task.checkCancellation()
            try work.add(1)
            steps += 1
            passed.insert(point)
            switch word(point) {
            case .nothing:
                break walk
            case .symbol(let symbol):
                answer = !symbol.utf8.elementsEqual("OBJC_CLASS_$__TtCs12_SwiftObject".utf8)
                break walk
            case .point(let next, let mapped):
                point = next
                if !mapped {
                    answer = true
                    break walk
                }
            }
        }
        for one in passed { known[one] = answer }
        return answer
    }
}
