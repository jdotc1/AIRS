// Unspecialized generic code that keeps values of generic types in run-time sized stack blocks, and types
// imported from C passed as metadata. Compiled and read as data, never run.
import Imported

nonisolated(unsafe) var total = 0
nonisolated(unsafe) var seed = 3

@inline(never) func poke() { total &+= seed }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func change<T>(_ value: inout T, _ other: T) { value = other; poke() }

// MARK: - Values on the stack (public: any type can arrive)

public func one<T>(_ x: T, _ y: T, _ out: UnsafeMutablePointer<T>) {
    var a = x
    change(&a, y)
    out.initialize(to: a)
}
public func two<T, U>(_ x: T, _ y: U, _ out: UnsafeMutablePointer<T>, _ other: UnsafeMutablePointer<U>) {
    var a = x
    var b = y
    change(&a, x)
    change(&b, y)
    out.initialize(to: a)
    other.initialize(to: b)
}
public func three<T, U, V>(_ x: T, _ y: U, _ z: V, _ first: UnsafeMutablePointer<T>, _ second: UnsafeMutablePointer<U>, _ third: UnsafeMutablePointer<V>) {
    var a = x
    var b = y
    var c = z
    change(&c, z)
    change(&b, y)
    change(&a, x)
    poke()
    third.initialize(to: c)
    second.initialize(to: b)
    first.initialize(to: a)
}
public func optional<T>(_ x: T, _ out: UnsafeMutablePointer<T>) {
    var held: T? = x
    change(&held, nil)
    if let value = held { out.initialize(to: value) }
}
public func result<T, E: Error>(_ x: T, _ failure: E, _ out: UnsafeMutablePointer<T>) {
    var held: Result<T, E> = .success(x)
    change(&held, .failure(failure))
    switch held {
    case .success(let value): out.initialize(to: value)
    case .failure: poke()
    }
}
public func loop<T>(_ x: T, _ y: T, _ out: UnsafeMutablePointer<T>) {
    var kept = x
    for _ in 0..<seed {
        change(&kept, y)
        poke()
    }
    out.initialize(to: kept)
    poke()
}
public func branch<T>(_ x: T, _ y: T, _ out: UnsafeMutablePointer<T>) {
    var kept = x
    if seed > 2 {
        change(&kept, y)
    } else {
        poke()
        poke()
    }
    out.initialize(to: kept)
    (out + 1).initialize(to: kept)
}

typealias Wide = (Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int,
                  Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int)
@inline(never) func fill(_ wide: inout Wide) { wide.0 = seed; wide.39 = seed &+ 1 }
@inline(never) func next() -> Int { seed &+= 1; return seed }

/// Many values live over calls, and a large fixed local beside the run-time sized one.
public func crowded<T>(_ x: T, _ y: T, _ out: UnsafeMutablePointer<T>) {
    var wide: Wide = (0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
    fill(&wide)
    let a = next(), b = next(), c = next(), d = next(), e = next(), f = next(), g = next(), h = next()
    let i = next(), j = next(), k = next(), l = next(), m = next(), n = next(), o = next(), p = next()
    var kept = x
    change(&kept, y)
    fill(&wide)
    out.initialize(to: kept)
    change(&kept, x)
    (out + 1).initialize(to: kept)
    total &+= a &+ b &* c &+ d &* e &+ f &* g &+ h &* i &+ j &* k &+ l &* m &+ n &* o &+ p &+ wide.0 &+ wide.39
}

public final class Tank {
    public var level = 0
    public func keep<T>(_ x: T, _ y: T, _ out: UnsafeMutablePointer<T>) {
        var a = x
        change(&a, y)
        level &+= 1
        out.initialize(to: a)
    }
}
public struct Crank {
    public var turns = 0
    public func keep<T>(_ x: T, _ y: T, _ out: UnsafeMutablePointer<T>) {
        var a = x
        change(&a, y)
        total &+= turns
        out.initialize(to: a)
        poke()
    }
}
public func eat<T>(_ x: consuming T, _ y: T, _ out: UnsafeMutablePointer<T>) {
    change(&x, y)
    out.initialize(to: x)
    poke()
    poke()
}

// MARK: - More values than the registers that calls keep

public func five<A, B, C, D, E>(_ v0: A, _ v1: B, _ v2: C, _ v3: D, _ v4: E, _ o0: UnsafeMutablePointer<A>, _ o1: UnsafeMutablePointer<B>, _ o2: UnsafeMutablePointer<C>, _ o3: UnsafeMutablePointer<D>, _ o4: UnsafeMutablePointer<E>) {
    var k0 = v0
    var k1 = v1
    var k2 = v2
    var k3 = v3
    var k4 = v4
    change(&k0, v0)
    change(&k1, v1)
    change(&k2, v2)
    change(&k3, v3)
    change(&k4, v4)
    poke()
    o4.initialize(to: k4)
    o3.initialize(to: k3)
    o2.initialize(to: k2)
    o1.initialize(to: k1)
    o0.initialize(to: k0)
    o0.initialize(to: k0)
    o1.initialize(to: k1)
    o2.initialize(to: k2)
    o3.initialize(to: k3)
    o4.initialize(to: k4)
}
public func seven<A, B, C, D, E, F, G>(_ v0: A, _ v1: B, _ v2: C, _ v3: D, _ v4: E, _ v5: F, _ v6: G, _ o0: UnsafeMutablePointer<A>, _ o1: UnsafeMutablePointer<B>, _ o2: UnsafeMutablePointer<C>, _ o3: UnsafeMutablePointer<D>, _ o4: UnsafeMutablePointer<E>, _ o5: UnsafeMutablePointer<F>, _ o6: UnsafeMutablePointer<G>) {
    var k0 = v0
    var k1 = v1
    var k2 = v2
    var k3 = v3
    var k4 = v4
    var k5 = v5
    var k6 = v6
    change(&k0, v0)
    change(&k1, v1)
    change(&k2, v2)
    change(&k3, v3)
    change(&k4, v4)
    change(&k5, v5)
    change(&k6, v6)
    poke()
    o6.initialize(to: k6)
    o5.initialize(to: k5)
    o4.initialize(to: k4)
    o3.initialize(to: k3)
    o2.initialize(to: k2)
    o1.initialize(to: k1)
    o0.initialize(to: k0)
    o0.initialize(to: k0)
    o1.initialize(to: k1)
    o2.initialize(to: k2)
    o3.initialize(to: k3)
    o4.initialize(to: k4)
    o5.initialize(to: k5)
    o6.initialize(to: k6)
}
public func fourCrowded<A, B, C, D>(_ v0: A, _ v1: B, _ v2: C, _ v3: D, _ o0: UnsafeMutablePointer<A>, _ o1: UnsafeMutablePointer<B>, _ o2: UnsafeMutablePointer<C>, _ o3: UnsafeMutablePointer<D>) {
    var k0 = v0
    var k1 = v1
    var k2 = v2
    var k3 = v3
    let a = next(), b = next(), c = next(), d = next(), e = next(), f = next(), g = next(), h = next()
    change(&k0, v0)
    change(&k1, v1)
    change(&k2, v2)
    change(&k3, v3)
    poke()
    total &+= a &+ b &* c &+ d &* e &+ f &* g &+ h
    o3.initialize(to: k3)
    o2.initialize(to: k2)
    o1.initialize(to: k1)
    o0.initialize(to: k0)
    o0.initialize(to: k0)
    o1.initialize(to: k1)
    o2.initialize(to: k2)
    o3.initialize(to: k3)
}

// MARK: - Types imported from C

struct Note { var box: AnyObject; var count: Int }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func pointed<T>(_ x: T, _ out: UnsafeMutableRawPointer) { out.assumingMemoryBound(to: T.self).initialize(to: x) }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func coloured<T>(_ x: T, _ out: UnsafeMutableRawPointer) { out.assumingMemoryBound(to: T.self).initialize(to: x); poke() }
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func mixed<T>(_ x: T, _ out: UnsafeMutableRawPointer) { poke(); out.assumingMemoryBound(to: T.self).initialize(to: x) }

public func imported(_ box: AnyObject, _ out: UnsafeMutableRawPointer) {
    pointed(CPoint(first: 1, second: 2), out)
    coloured(CColor.green, out)
    mixed(CSpan(pointer: nil, count: seed), out)
    mixed(Note(box: box, count: seed), out)
}
