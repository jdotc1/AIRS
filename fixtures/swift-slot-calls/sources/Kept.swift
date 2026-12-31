// A caller with a sized stack block calls a short function that saves callee-saved registers, calls once and
// restores them. The caller keeps a type or its table in that register. Compiled and read as data, never run.

nonisolated(unsafe) var total = 0
nonisolated(unsafe) var seed = 3

// Too long and branching: the flow takes its summary and does not go through it.
@inline(never) func spin() { for i in 0..<seed { total &+= i } }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func touch<T>(_ p: inout T) { spin() }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) private func receive<T>(_ value: T, _ out: UnsafeMutablePointer<T>) { out.initialize(to: value); spin() }

// Short, one call: the flow goes through these.
@inline(never) func keepOne(_ a: Int) -> Int { spin(); return a }
@inline(never) func keepTwo(_ a: Int, _ b: Int) -> Int { spin(); return a ^ b }
@inline(never) func keepFour(_ a: Int, _ b: Int, _ c: Int, _ d: Int) -> Int { spin(); return a ^ b ^ c ^ d }

@_semantics("optimize.sil.specialize.generic.never")
public func behindOne<T>(_ x: T, _ out: UnsafeMutablePointer<T>) {
    var local = x
    touch(&local)
    total &+= keepOne(seed)
    out.initialize(to: local)
    (out + 1).initialize(to: local)
}

@_semantics("optimize.sil.specialize.generic.never")
public func behindTwo<T>(_ x: T, _ out: UnsafeMutablePointer<T>) {
    var local = x
    touch(&local)
    total &+= keepTwo(seed, total)
    out.initialize(to: local)
    receive(local, out + 1)
    (out + 2).initialize(to: local)
}

@_semantics("optimize.sil.specialize.generic.never")
public func behindFour<T>(_ x: T, _ out: UnsafeMutablePointer<T>) {
    var local = x
    touch(&local)
    total &+= keepFour(seed, total, seed &+ 1, total &+ 1)
    out.initialize(to: local)
    receive(local, out + 1)
    (out + 2).initialize(to: local)
}

// A type passed on behind the call: the callers of `receive` give String.
public func passedBehind(_ x: String, _ out: UnsafeMutablePointer<String>) {
    let kind = String.self
    var local = x
    touch(&local)
    total &+= keepTwo(seed, total)
    receive(local, out)
    total &+= MemoryLayout.size(ofValue: kind)
}

// Two and three types: the later ones are kept in x20 and x21.
@_semantics("optimize.sil.specialize.generic.never")
public func twoTypes<A, B>(_ a: A, _ b: B, _ out: UnsafeMutablePointer<A>, _ other: UnsafeMutablePointer<B>) {
    var first = a, second = b
    touch(&first)
    touch(&second)
    total &+= keepTwo(seed, total)
    other.initialize(to: second)
    (other + 1).initialize(to: second)
    out.initialize(to: first)
    (out + 1).initialize(to: first)
}

@_semantics("optimize.sil.specialize.generic.never")
public func threeTypes<A, B, C>(_ a: A, _ b: B, _ c: C, _ out: UnsafeMutablePointer<A>, _ other: UnsafeMutablePointer<B>, _ last: UnsafeMutablePointer<C>) {
    var first = a, second = b, third = c
    touch(&first)
    touch(&second)
    touch(&third)
    total &+= keepFour(seed, total, seed &+ 1, total &+ 1)
    last.initialize(to: third)
    (last + 1).initialize(to: third)
    other.initialize(to: second)
    out.initialize(to: first)
}

// Two saved pairs and, with PACIBSP, still at most 16 words.
@inline(never) func keepThree(_ a: Int, _ b: Int, _ c: Int) -> Int { spin(); return a ^ b ^ c }

@_semantics("optimize.sil.specialize.generic.never")
public func behindThree<T>(_ x: T, _ out: UnsafeMutablePointer<T>) {
    var local = x
    touch(&local)
    total &+= keepThree(seed, total, seed &+ 1)
    out.initialize(to: local)
    (out + 1).initialize(to: local)
}
