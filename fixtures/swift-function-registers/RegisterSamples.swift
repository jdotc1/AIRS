// Straight-line Swift functions with no external references. The compiler gives each
// function an input list in its final machine IR, after dropping unused arguments.

@inline(never) @_silgen_name("sample_add")
public func add(_ a: UInt64, _ b: UInt64) -> UInt64 { a &+ b }

@inline(never) @_silgen_name("sample_unused")
public func unused(_ ignored: UInt64, _ b: UInt64) -> UInt64 { b ^ 7 }

@inline(never) @_silgen_name("sample_constant")
public func constant(_ ignored: Double) -> UInt64 { 37 }

@inline(never) @_silgen_name("sample_mix")
public func mix(_ a: UInt64, _ b: Double, _ c: UInt64) -> UInt64 { b.bitPattern ^ a ^ c }

@inline(never) @_silgen_name("sample_double")
public func difference(_ a: Double, _ b: Double) -> Double { a - b }

@inline(never) @_silgen_name("sample_float")
public func product(_ a: Float, _ b: Float) -> Float { a * b }

@inline(never) @_silgen_name("sample_bits")
public func bits(_ a: UInt64) -> Double { Double(bitPattern: a) }

@inline(never) @_silgen_name("sample_eight")
public func eight(_ a: Double, _ b: Double, _ c: Double, _ d: Double,
                  _ e: Double, _ f: Double, _ g: Double, _ h: Double) -> Double {
    (a + b) * (c + d) - (e / f) + (g - h)
}

@inline(never) @_silgen_name("sample_read")
public func read(_ pointer: UnsafePointer<UInt64>) -> UInt64 { pointer.pointee }

@inline(never) @_silgen_name("sample_write")
public func write(_ pointer: UnsafeMutablePointer<UInt64>, _ value: UInt64) { pointer.pointee = value }
