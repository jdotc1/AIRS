// Function values that are received and then called: in loops, without a context, with a context that does
// not stand beside the function, at the end of an async function and in generic code. Each closure argument
// comes from a function that makes it at run time, so no callee is specialized for one closure.

public struct Halt: Error {
    public let code: Int
}

public nonisolated(unsafe) var sink = 0

// Internal functions of this file have their callers inside the image; public ones can be called from outside.

@inline(never) func shifted(_ n: Int) -> (Int) -> Int { { $0 &+ n } }
@inline(never) func scaled(_ n: Int) -> (Int) -> Int { { $0 &* n } }
@inline(never) func limited(_ n: Int) -> (Int) throws -> Int {
    { if $0 > n { throw Halt(code: $0) }; return $0 &+ n }
}
@inline(never) func refused(_ n: Int) -> (Int) throws -> Int {
    { if $0 == n { throw Halt(code: n) }; return $0 &- n }
}
@inline(never) func note(_ x: Int) { sink &+= x }

// MARK: 1. A closure argument called in a loop.

@inline(never) func sumInside(_ count: Int, _ body: (Int) -> Int) -> Int {
    var total = 0
    for i in 0..<count { total &+= body(i) }
    return total
}

@inline(never) public func sumOutside(_ count: Int, _ body: (Int) -> Int) -> Int {
    var total = 1
    for i in 0..<count { total ^= body(i) }
    return total
}

@inline(never) func trySumInside(_ count: Int, _ body: (Int) throws -> Int) throws -> Int {
    var total = 0
    for i in 0..<count { total &+= try body(i) }
    return total
}

@inline(never) public func trySumOutside(_ count: Int, _ body: (Int) throws -> Int) throws -> Int {
    var total = 1
    for i in 0..<count { total ^= try body(i) }
    return total
}

// So many values live over the call that the pair is kept in the frame.
@inline(never) func crowdInside(_ s: [Int], _ count: Int, _ body: (Int) -> Int) -> Int {
    var a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7], i = s[8], j = s[9]
    var k = s[10], l = s[11]
    var m = s[12], o = s[13], p = s[14], q = s[15], r = s[16], t = s[17], u = s[18], w = s[19]
    for n in 0..<count {
        let v = body(n)
        // The inner loop is the hot code, so the values of the round take the registers.
        for _ in 0..<v & 15 {
        m &+= v ^ o; o &+= v ^ p; p &+= v ^ q; q &+= v ^ r; r &+= v ^ t; t &+= v ^ u; u &+= v ^ w; w &+= v ^ m
        a &+= v ^ b; b &+= v ^ c; c &+= v ^ d; d &+= v ^ e; e &+= v ^ f; f &+= v ^ g
        g &+= v ^ h; h &+= v ^ i; i &+= v ^ j; j &+= v ^ k; k &+= v ^ l; l &+= v ^ a
        }
    }
    return a ^ b ^ c ^ d ^ e ^ f ^ g ^ h ^ i ^ j ^ k ^ l ^ m ^ o ^ p ^ q ^ r ^ t ^ u ^ w
}

@inline(never) public func crowdOutside(_ s: [Int], _ count: Int, _ body: (Int) -> Int) -> Int {
    var a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7], i = s[8], j = s[9]
    var k = s[10], l = s[11]
    var m = s[12], o = s[13], p = s[14], q = s[15], r = s[16], t = s[17], u = s[18], w = s[19]
    for n in 0..<count {
        let v = body(n)
        // The inner loop is the hot code, so the values of the round take the registers.
        for _ in 0..<v & 15 {
        m ^= v &+ o; o ^= v &+ p; p ^= v &+ q; q ^= v &+ r; r ^= v &+ t; t ^= v &+ u; u ^= v &+ w; w ^= v &+ m
        a ^= v &+ l; b ^= v &+ a; c ^= v &+ b; d ^= v &+ c; e ^= v &+ d; f ^= v &+ e
        g ^= v &+ f; h ^= v &+ g; i ^= v &+ h; j ^= v &+ i; k ^= v &+ j; l ^= v &+ k
        }
    }
    return a &+ b &+ c &+ d &+ e &+ f &+ g &+ h &+ i &+ j &+ k &+ l &+ m &+ o &+ p &+ q &+ r &+ t &+ u &+ w
}

@inline(never) func tryCrowdInside(_ s: [Int], _ count: Int, _ body: (Int) throws -> Int) throws -> Int {
    var a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7], i = s[8], j = s[9]
    var k = s[10], l = s[11]
    for n in 0..<count {
        let v = try body(n)
        a &+= v &- b; b &+= v &- c; c &+= v &- d; d &+= v &- e; e &+= v &- f; f &+= v &- g
        g &+= v &- h; h &+= v &- i; i &+= v &- j; j &+= v &- k; k &+= v &- l; l &+= v &- a
    }
    return a ^ b ^ c ^ d ^ e ^ f ^ g ^ h ^ i ^ j ^ k ^ l
}

@inline(never) public func tryCrowdOutside(_ s: [Int], _ count: Int, _ body: (Int) throws -> Int) throws -> Int {
    var a = s[0], b = s[1], c = s[2], d = s[3], e = s[4], f = s[5], g = s[6], h = s[7], i = s[8], j = s[9]
    var k = s[10], l = s[11]
    for n in 0..<count {
        let v = try body(n)
        a ^= v &- l; b ^= v &- a; c ^= v &- b; d ^= v &- c; e ^= v &- d; f ^= v &- e
        g ^= v &- f; h ^= v &- g; i ^= v &- h; j ^= v &- i; k ^= v &- j; l ^= v &- k
    }
    return a &+ b &+ c &+ d &+ e &+ f &+ g &+ h &+ i &+ j &+ k &+ l
}

// The loop also appends to an array and calls another function of the image.
@inline(never) func gatherInside(_ count: Int, _ body: (Int) -> Int) -> [Int] {
    var out: [Int] = []
    for i in 0..<count {
        let v = body(i)
        out.append(v)
        note(v)
    }
    return out
}

@inline(never) public func gatherOutside(_ count: Int, _ body: (Int) -> Int) -> [Int] {
    var out: [Int] = [count]
    for i in 1..<count {
        note(i)
        out.append(body(i) ^ i)
    }
    return out
}

@inline(never) func catchInside(_ count: Int, _ body: (Int) throws -> Int) -> Int {
    var total = 0
    for i in 0..<count {
        do { total &+= try body(i) } catch let halt as Halt { total &-= halt.code } catch {}
    }
    return total
}

@inline(never) public func catchOutside(_ count: Int, _ body: (Int) throws -> Int) -> Int {
    var total = 5
    for i in 0..<count {
        do { total ^= try body(i) } catch { note(total) }
    }
    return total
}

// Handed through two more functions before the call.
@inline(never) func lastInside(_ count: Int, _ body: (Int) -> Int) -> Int {
    var total = 2
    for i in 0..<count { total = total &* 3 &+ body(i) }
    return total
}
@inline(never) func middleInside(_ count: Int, _ body: (Int) -> Int) -> Int { note(count); return lastInside(count &+ 1, body) }
@inline(never) func firstInside(_ count: Int, _ body: (Int) -> Int) -> Int { middleInside(count &+ 2, body) &+ 1 }

@inline(never) public func lastOutside(_ count: Int, _ body: (Int) -> Int) -> Int {
    var total = 9
    for i in 0..<count { total = total &* 5 ^ body(i) }
    return total
}
@inline(never) public func middleOutside(_ count: Int, _ body: (Int) -> Int) -> Int { note(count ^ 1); return lastOutside(count &+ 3, body) }
@inline(never) public func firstOutside(_ count: Int, _ body: (Int) -> Int) -> Int { middleOutside(count &+ 4, body) ^ 7 }

public func runLoops(_ n: Int, _ s: [Int]) throws -> Int {
    var total = sumInside(n, shifted(n)) &+ sumInside(n, scaled(n))
    total &+= sumOutside(n, shifted(n &+ 1)) &+ sumOutside(n, scaled(n &+ 1))
    total &+= try trySumInside(n, limited(n)) &+ trySumInside(n, refused(n))
    total &+= try trySumOutside(n, limited(n &+ 1)) &+ trySumOutside(n, refused(n &+ 1))
    total &+= crowdInside(s, n, shifted(2)) &+ crowdInside(s, n, scaled(3))
    total &+= crowdOutside(s, n, shifted(4)) &+ crowdOutside(s, n, scaled(5))
    total &+= try tryCrowdInside(s, n, limited(6)) &+ tryCrowdInside(s, n, refused(7))
    total &+= try tryCrowdOutside(s, n, limited(8)) &+ tryCrowdOutside(s, n, refused(9))
    total &+= gatherInside(n, shifted(10)).count &+ gatherInside(n, scaled(11)).count
    total &+= gatherOutside(n, shifted(12)).count &+ gatherOutside(n, scaled(13)).count
    total &+= catchInside(n, limited(14)) &+ catchInside(n, refused(15))
    total &+= catchOutside(n, limited(16)) &+ catchOutside(n, refused(17))
    total &+= firstInside(n, shifted(18)) &+ firstInside(n, scaled(19))
    total &+= firstOutside(n, shifted(20)) &+ firstOutside(n, scaled(21))
    return total
}

// MARK: 2. A target without context.

@inline(never) func halved(_ x: Int) -> Int { note(x &+ 2); return x >> 1 }
@inline(never) func squared(_ x: Int) -> Int { note(x &+ 3); return x &* x }

// Two free functions that differ only in the helper they call. The compiler does not merge them: their calls
// stay direct. `@convention(thin)` is not used: the compiler reports "nontrivial thin function reference" for
// a function passed to such a parameter.
@inline(never) public func walkHalved(_ x: Int) -> Int {
    var total = halved(x)
    total &+= halved(total ^ x)
    note(total)
    total &+= halved(total &+ x)
    note(total &* 3)
    total &+= halved(total &- x)
    total &+= halved(total &* x)
    return total ^ x
}
@inline(never) public func walkSquared(_ x: Int) -> Int {
    var total = squared(x)
    total &+= squared(total ^ x)
    note(total)
    total &+= squared(total &+ x)
    note(total &* 3)
    total &+= squared(total &- x)
    total &+= squared(total &* x)
    return total ^ x
}

// Two methods that differ only in the helper they call: the compiler can merge them into one that takes the
// helper's address. The context register holds the object, which the helper does not take.
public final class Tally {
    var first: Int, second: Int, third: Int
    public init(_ n: Int) { first = n; second = n &+ 1; third = n &+ 2 }

    @inline(never) public func viaHalved(_ x: Int) -> Int {
        first &+= halved(x &+ first)
        second &+= halved(x &+ second)
        third &+= first ^ second
        note(third)
        return third &+ halved(third)
    }
    @inline(never) public func viaSquared(_ x: Int) -> Int {
        first &+= squared(x &+ first)
        second &+= squared(x &+ second)
        third &+= first ^ second
        note(third)
        return third &+ squared(third)
    }
}

public func runThin(_ n: Int, _ t: Tally) -> Int {
    var total = walkHalved(n) &+ walkSquared(n)
    total &+= t.viaHalved(n) &+ t.viaSquared(n)
    return total
}

// MARK: 3. A context that does not stand beside the function.

public final class Meter {
    var level: Int, peak: Int
    public init(_ n: Int) { level = n; peak = n &* 2 }
    @inline(never) func rise(_ x: Int) -> Int { level &+= x; peak = max(peak, level); return level }
    @inline(never) func fall(_ x: Int) -> Int { level &-= x; peak = min(peak, level); return peak }
}

// The receiver is an argument, and the method's address is what the compiler adds when it merges.
@inline(never) func riseOften(_ m: Meter, _ x: Int) -> Int {
    var total = m.rise(x)
    total &+= m.rise(total ^ x)
    note(total)
    total &+= m.rise(total &+ m.level)
    return total ^ m.peak
}
@inline(never) func fallOften(_ m: Meter, _ x: Int) -> Int {
    var total = m.fall(x)
    total &+= m.fall(total ^ x)
    note(total)
    total &+= m.fall(total &+ m.level)
    return total ^ m.peak
}

public final class Gauge {
    var offset: Int, meter: Meter
    public init(_ n: Int, _ m: Meter) { offset = n; meter = m }
    @inline(never) func up(_ x: Int) -> Int { offset &+= x; note(offset); return offset }
    @inline(never) func down(_ x: Int) -> Int { offset &-= x; note(offset &+ 1); return offset }

    // The own context is passed on.
    @inline(never) public func climb(_ x: Int) -> Int {
        var total = up(x)
        total &+= up(total ^ x)
        note(total)
        total &+= up(total &+ offset)
        return total ^ offset
    }
    @inline(never) public func descend(_ x: Int) -> Int {
        var total = down(x)
        total &+= down(total ^ x)
        note(total)
        total &+= down(total &+ offset)
        return total ^ offset
    }

    // The context is loaded from an object.
    @inline(never) public func climbMeter(_ x: Int) -> Int {
        var total = meter.rise(x &+ 1)
        total &+= meter.rise(total ^ offset)
        note(total &* 3)
        total &+= meter.rise(total &+ x)
        return total ^ x
    }
    @inline(never) public func descendMeter(_ x: Int) -> Int {
        var total = meter.fall(x &+ 1)
        total &+= meter.fall(total ^ offset)
        note(total &* 3)
        total &+= meter.fall(total &+ x)
        return total ^ x
    }
}

// The context is a new object.
@inline(never) func keep(_ m: Meter) { sink &+= m.level }

@inline(never) func freshRise(_ x: Int) -> Int {
    let m = Meter(x)
    keep(m)
    var total = m.rise(x &+ 3)
    total &+= m.rise(total ^ x)
    note(total)
    keep(m)
    return total ^ m.peak
}
@inline(never) func freshFall(_ x: Int) -> Int {
    let m = Meter(x)
    keep(m)
    var total = m.fall(x &+ 3)
    total &+= m.fall(total ^ x)
    note(total)
    keep(m)
    return total ^ m.peak
}

public func runContexts(_ n: Int, _ m: Meter, _ g: Gauge) -> Int {
    var total = riseOften(m, n) &+ fallOften(m, n)
    total &+= g.climb(n) &+ g.descend(n)
    total &+= g.climbMeter(n) &+ g.descendMeter(n)
    total &+= freshRise(n) &+ freshFall(n)
    return total
}

// MARK: 4. An async continuation that is received and called last.

@inline(never) func laterShift(_ n: Int) -> (Int) async -> Int { { $0 &+ n } }
@inline(never) func laterScale(_ n: Int) -> (Int) async -> Int { { $0 &* n } }
@inline(never) func laterLimit(_ n: Int) -> (Int) async throws -> Int {
    { if $0 > n { throw Halt(code: $0) }; return $0 &+ n }
}
@inline(never) func laterRefuse(_ n: Int) -> (Int) async throws -> Int {
    { if $0 == n { throw Halt(code: n) }; return $0 &- n }
}

@inline(never) func finishInside(_ x: Int, _ then: (Int) async -> Int) async -> Int { await then(x &+ 1) }
@inline(never) public func finishOutside(_ x: Int, _ then: (Int) async -> Int) async -> Int { await then(x ^ 3) }
@inline(never) func tryFinishInside(_ x: Int, _ then: (Int) async throws -> Int) async throws -> Int {
    try await then(x &+ 5)
}
@inline(never) public func tryFinishOutside(_ x: Int, _ then: (Int) async throws -> Int) async throws -> Int {
    try await then(x ^ 6)
}

public func runLater(_ n: Int) async throws -> Int {
    var total = await finishInside(n, laterShift(n))
    total &+= await finishInside(n, laterScale(n))
    total &+= await finishOutside(n, laterShift(2))
    total &+= await finishOutside(n, laterScale(3))
    total &+= try await tryFinishInside(n, laterLimit(4))
    total &+= try await tryFinishInside(n, laterRefuse(5))
    total &+= try await tryFinishOutside(n, laterLimit(6))
    total &+= try await tryFinishOutside(n, laterRefuse(7))
    return total
}

// MARK: 5. Generic map and filter over an element type that is not specialized.

@_optimize(none) @inline(never) func opaque<T>(_ value: T) -> T { value }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func mapInside<T, U>(_ items: [T], _ change: (T) throws -> U) rethrows -> [U] {
    var out: [U] = []
    for item in items { out.append(try change(item)) }
    return out
}

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) public func mapOutside<T, U>(_ items: [T], _ change: (T) throws -> U) rethrows -> [U] {
    var out: [U] = []
    out.reserveCapacity(items.count)
    for item in items.reversed() { out.append(try change(item)) }
    return out
}

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func filterInside<T>(_ items: [T], _ wanted: (T) throws -> Bool) rethrows -> [T] {
    var out: [T] = []
    for item in items where try wanted(item) { out.append(item) }
    return out
}

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) public func filterOutside<T>(_ items: [T], _ wanted: (T) throws -> Bool) rethrows -> [T] {
    var out: [T] = []
    for item in items.reversed() where !(try wanted(item)) { out.append(item) }
    return out
}

@inline(never) func below(_ n: Int) -> (Int) throws -> Bool {
    { if $0 == n { throw Halt(code: n) }; return $0 < n }
}
@inline(never) func odd(_ n: Int) -> (Int) throws -> Bool {
    { if $0 > n &* 9 { throw Halt(code: $0) }; return $0 & 1 == 1 }
}

public func runGeneric(_ n: Int, _ items: [Int]) throws -> Int {
    var total = try mapInside(items, limited(n)).count
    total &+= try mapInside(items, refused(n)).count
    total &+= try mapOutside(items, limited(2)).count &+ mapOutside(items, refused(3)).count
    total &+= try filterInside(items, below(n)).count &+ filterInside(items, odd(n)).count
    total &+= try filterOutside(items, below(4)).count &+ filterOutside(items, odd(5)).count
    return total
}
