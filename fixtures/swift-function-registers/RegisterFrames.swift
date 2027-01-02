// All three functions form one self-contained group. The two callers keep
// integer and floating-point operands alive across a direct call.

@inline(never) @_silgen_name("frame_leaf")
public func leaf(_ x: Double, _ y: UInt64) -> Double {
    x + Double(bitPattern: y)
}

@inline(never) @_silgen_name("frame_one")
public func one(_ a: Double, _ b: Double, _ c: UInt64, _ d: UInt64) -> Double {
    let value = leaf(a, c)
    return value * b + Double(bitPattern: d)
}

@inline(never) @_silgen_name("frame_two")
public func two(_ a: Double, _ b: Double, _ c: UInt64, _ d: UInt64) -> Double {
    let left = leaf(a, c)
    let right = leaf(b, d)
    return left - right
}
