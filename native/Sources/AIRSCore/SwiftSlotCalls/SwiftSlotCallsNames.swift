/// §3, *Words that lead behind a start*: the names of a `__swift5_typeref` section.
enum SCNames {
    /// Whether the four bytes at `position` all belong to one name. The positions asked ascend, with `next` from 0.
    static func holds(_ names: [Range<Int>], _ position: Int, _ next: inout Int) -> Bool {
        while next < names.count && names[next].upperBound <= position { next += 1 }
        return next < names.count && names[next].lowerBound <= position && position + 4 <= names[next].upperBound
    }

    /// The names among `count` bytes, ascending, each from its first byte to behind its zero.
    static func read(_ count: Int, _ byte: (Int) -> UInt8) -> [Range<Int>] {
        var names: [Range<Int>] = []
        /// The places from which a name was read in vain: whoever comes to one reads the same bytes.
        var vain = [Bool](repeating: false, count: count)
        /// The first zero at or behind the last place asked; the places asked ascend.
        var zero = 0
        var first = 0
        while first < count {
            if byte(first) == 0 { first += 1; continue }
            var place = first, visited: [Int] = [], whole = false
            while place < count, !vain[place] {
                let value = byte(place)
                if value == 0 { whole = true; break }
                visited.append(place)
                if (0x01...0x17).contains(value) { place += 5 }
                else if (0x21...0x7e).contains(value) || value == 0xff { place += 1 }
                else { break }
            }
            if whole {
                names.append(first..<place + 1)
                first = place + 1
            } else {
                for at in visited { vain[at] = true }
                zero = max(zero, first + 1)
                while zero < count && byte(zero) != 0 { zero += 1 }
                first = zero + 1
            }
        }
        return names
    }
}
