// Where two paths meet, one of which has the address of a local in a register and one of which does not.
// The witness tables of the types are kept in slots and loaded again behind the meeting. What the flow keeps is
// the same on both architectures; a row is proven where the metadata is proven: by the discriminator on arm64e,
// and on either when it comes from an accessor (the imported types) or from callers that are all in the image.

import Foundation

@inline(never) func sink(_ p: inout Int) { seen &+= p; p &+= 1 }
@inline(never) func sink2(_ p: inout (Int, Int, Int)) { seen &+= p.0; p.1 &+= 1 }
@inline(never) func tick() { seen &+= 1 }
@inline(never) func keep<T>(_ value: T) { seen &+= MemoryLayout<T>.size }
nonisolated(unsafe) var seen = 0

public func onOnePath<T0, T1, T2, T3>(_ a0: T0, _ a1: T1, _ a2: T2, _ a3: T3, _ f: Bool, _ n: Int) -> Int {
    var s = 0, t = 0, u = 0
    var w = (0, 0, 0)
    if f { sink(&t); tick(); sink(&t) }
    tick()
    var c0: [T0] = []; tick()
    var c1: [T1] = []; tick()
    var c2: [T2] = []; tick()
    var c3: [T3] = []; tick()
    let d0 = a0; tick()
    c0.append(d0); c0.append(a0); tick()
    let d1 = a1; tick()
    c1.append(d1); c1.append(a1); tick()
    let d2 = a2; tick()
    c2.append(d2); c2.append(a2); tick()
    let d3 = a3; tick()
    c3.append(d3); c3.append(a3); tick()
    keep(c0); keep(c1); keep(c2); keep(c3)
    return s &+ t &+ u &+ w.0
}

public func handedOnInALoop<T0, T1, T2, T3>(_ a0: T0, _ a1: T1, _ a2: T2, _ a3: T3, _ f: Bool, _ n: Int) -> Int {
    var s = 0, t = 0, u = 0
    var w = (0, 0, 0)
    var i = 0
    while i < n { sink(&t); tick(); i &+= 1 }
    tick()
    var c0: [T0] = []; tick()
    var c1: [T1] = []; tick()
    var c2: [T2] = []; tick()
    var c3: [T3] = []; tick()
    let d0 = a0; tick()
    c0.append(d0); c0.append(a0); tick()
    let d1 = a1; tick()
    c1.append(d1); c1.append(a1); tick()
    let d2 = a2; tick()
    c2.append(d2); c2.append(a2); tick()
    let d3 = a3; tick()
    c3.append(d3); c3.append(a3); tick()
    keep(c0); keep(c1); keep(c2); keep(c3)
    return s &+ t &+ u &+ w.0
}

public func ofATupleOnOnePath<T0, T1, T2, T3>(_ a0: T0, _ a1: T1, _ a2: T2, _ a3: T3, _ f: Bool, _ n: Int) -> Int {
    var s = 0, t = 0, u = 0
    var w = (0, 0, 0)
    if f { sink2(&w); tick(); sink2(&w) }
    tick()
    var c0: [T0] = []; tick()
    var c1: [T1] = []; tick()
    var c2: [T2] = []; tick()
    var c3: [T3] = []; tick()
    let d0 = a0; tick()
    c0.append(d0); c0.append(a0); tick()
    let d1 = a1; tick()
    c1.append(d1); c1.append(a1); tick()
    let d2 = a2; tick()
    c2.append(d2); c2.append(a2); tick()
    let d3 = a3; tick()
    c3.append(d3); c3.append(a3); tick()
    keep(c0); keep(c1); keep(c2); keep(c3)
    return s &+ t &+ u &+ w.0
}

public func ofTwoLocals<T0, T1, T2, T3>(_ a0: T0, _ a1: T1, _ a2: T2, _ a3: T3, _ f: Bool, _ n: Int) -> Int {
    var s = 0, t = 0, u = 0
    var w = (0, 0, 0)
    if f { sink(&t); tick(); sink(&t) } else { sink(&u); tick(); sink(&u) }
    tick()
    var c0: [T0] = []; tick()
    var c1: [T1] = []; tick()
    var c2: [T2] = []; tick()
    var c3: [T3] = []; tick()
    let d0 = a0; tick()
    c0.append(d0); c0.append(a0); tick()
    let d1 = a1; tick()
    c1.append(d1); c1.append(a1); tick()
    let d2 = a2; tick()
    c2.append(d2); c2.append(a2); tick()
    let d3 = a3; tick()
    c3.append(d3); c3.append(a3); tick()
    keep(c0); keep(c1); keep(c2); keep(c3)
    return s &+ t &+ u &+ w.0
}

public func ofImportedTypes(_ a0: URL, _ a1: UUID, _ a2: Date, _ a3: URL, _ f: Bool) -> Int {
    var t = 0
    if f { sink(&t); tick(); sink(&t) }
    tick()
    var c0: [URL] = []; tick()
    var c1: [UUID] = []; tick()
    var c2: [Date] = []; tick()
    var c3: [URL] = []; tick()
    let d0 = a0; tick()
    c0.append(d0); c0.append(a0); tick()
    let d1 = a1; tick()
    c1.append(d1); c1.append(a1); tick()
    let d2 = a2; tick()
    c2.append(d2); c2.append(a2); tick()
    let d3 = a3; tick()
    c3.append(d3); c3.append(a3); tick()
    keep(c0); keep(c1); keep(c2); keep(c3)
    return t
}

// Every caller of this one is here.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func passedIn<T0, T1, T2, T3>(_ a0: T0, _ a1: T1, _ a2: T2, _ a3: T3, _ f: Bool) -> Int {
    var t = 0
    if f { sink(&t); tick(); sink(&t) }
    tick()
    var c0: [T0] = []; tick()
    var c1: [T1] = []; tick()
    var c2: [T2] = []; tick()
    var c3: [T3] = []; tick()
    let d0 = a0; tick()
    c0.append(d0); c0.append(a0); tick()
    let d1 = a1; tick()
    c1.append(d1); c1.append(a1); tick()
    let d2 = a2; tick()
    c2.append(d2); c2.append(a2); tick()
    let d3 = a3; tick()
    c3.append(d3); c3.append(a3); tick()
    keep(c0); keep(c1); keep(c2); keep(c3)
    return t
}

public func callsPassedIn(_ a: Int, _ b: String, _ c: [Int], _ d: Double, _ f: Bool) -> Int {
    passedIn(a, b, c, d, f) &+ passedIn(b, a, d, c, f)
}
