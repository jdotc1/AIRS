// Calls through function values, async returns and direct async calls. One shape for each function; the
// comments say which shapes must not give what their form suggests. Compiled and read as data, never run.
import Foundation

nonisolated(unsafe) var seed = 3
nonisolated(unsafe) var total = 0
// Written from outside, so that no test of it is folded away.
public func setSeed(_ value: Int) { seed = value }
@inline(never) func note() { total &+= seed }
@inline(never) func leaf(_ x: Int) -> Int { x &* 7 &+ 1 }

public final class Obj {
    var n = 0
    public init() {}
    @inline(never) func poke() { n &+= seed }
    // N: self in x20 beside a function pointer.
    @inline(never) public func method(_ cb: @convention(c) () -> Void) { cb(); n &+= 1 }
    @inline(never) public func methodSwift(_ f: (Int) -> Int) -> Int { n &+= f(n); return n }
}

// Targets. Each body differs so that no two are merged.
@inline(never) func plusOne(_ x: Int) -> Int { note(); return x &+ 1 }
@inline(never) func timesTwo(_ x: Int) -> Int { note(); return x &* 2 }
@inline(never) func minusThree(_ x: Int) -> Int { note(); return x &- 3 }
@inline(never) func xorFour(_ x: Int) -> Int { note(); return x ^ 4 }

// MARK: one thick argument (closed: every caller passes a function of the image)

@inline(never) func thick(_ f: (Int) -> Int) -> Int { f(1) &+ 5 }
@inline(never) func twice(_ f: (Int) -> Int) -> Int { f(f(2)) }
@inline(never) func looped(_ all: [(Int) -> Int]) -> Int { var t = 0; for f in all { t &+= f(t) }; return t }
@inline(never) func afterLeaf(_ f: (Int) -> Int, _ x: Int) -> Int { let y = leaf(x); return f(y) &+ 2 }
@inline(never) func level1(_ f: (Int) -> Int) -> Int { level2(f) &+ 1 }
@inline(never) func level2(_ f: (Int) -> Int) -> Int { level3(f) &+ 2 }
@inline(never) func level3(_ f: (Int) -> Int) -> Int { f(3) &+ 3 }
@inline(never) func two(_ f: (Int) -> Int, _ g: (Int) -> Int) -> Int { g(f(4)) &+ 4 }
@inline(never) func recurse(_ f: (Int) -> Int, _ n: Int) -> Int { n > 0 ? recurse(f, n &- 1) &+ f(n) : 0 }
@inline(never) func ping(_ f: (Int) -> Int, _ n: Int) -> Int { n > 0 ? pong(f, n &- 1) &+ f(n) : 1 }
@inline(never) func pong(_ f: (Int) -> Int, _ n: Int) -> Int { n > 0 ? ping(f, n &- 1) ^ f(n) : 2 }
// N: two functions that call each other and nothing else does.
@inline(never) func lonelyA(_ f: (Int) -> Int, _ n: Int) -> Int { n > 0 ? lonelyB(f, n &- 1) &+ f(n) : 1 }
@inline(never) func lonelyB(_ f: (Int) -> Int, _ n: Int) -> Int { n > 0 ? lonelyA(f, n &- 2) &- f(n) : 2 }
@inline(never) func either(_ f: (Int) -> Int, _ g: (Int) -> Int) -> Int { let h = seed > 2 ? f : g; return h(5) &+ 1 }
@inline(never) func branched(_ f: (Int) -> Int, _ g: (Int) -> Int) -> Int {
    var h = f
    if seed > 9 { note(); h = g }
    return h(6) &+ 1
}
@inline(never) func pick() -> (Int) -> Int { if seed > 2 { return plusOne }; return timesTwo }
@inline(never) func pickCaptured(_ k: Int) -> (Int) -> Int { seed > 2 ? { $0 &+ k } : { $0 &* k } }
@inline(never) func pickTwoCaptures(_ a: Int, _ b: Int) -> (Int) -> Int { seed > 2 ? { $0 &+ a &* b } : { $0 &* a &- b } }

public func argumentCallers(_ k: Int) -> Int {
    var f: (Int) -> Int = xorFour
    if seed > 1 { f = minusThree }
    let g = pickCaptured(k)
    var t = thick(f) &+ thick(g) &+ thick(pickTwoCaptures(k, seed))
    t &+= twice(pick()) &+ looped([f, g, plusOne])
    t &+= afterLeaf(f, k) &+ afterLeaf(g, k)
    t &+= level1(f) &+ level1(g)
    t &+= two(f, g) &+ two(g, pick())
    t &+= recurse(f, k) &+ recurse(g, k)
    t &+= ping(f, k) &+ pong(g, k)
    t &+= either(f, g) &+ either(plusOne, timesTwo)
    t &+= branched(f, pick())
    return t
}

// MARK: open on purpose

// N: an exported function, whose callers can be in another image.
public func exported(_ f: (Int) -> Int) -> Int { f(7) &+ 1 }
public func exportedCaller() -> Int { exported(pick()) }
// N: the address of the function is kept in a global.
@inline(never) func stored(_ f: (Int) -> Int) -> Int { f(8) &+ 2 }
nonisolated(unsafe) var table: [((Int) -> Int) -> Int] = [stored]
public func storedCaller() -> Int { stored(pick()) &+ table[0](pick()) }
// N: the function is passed as a value.
@inline(never) func passedAsValue(_ f: (Int) -> Int) -> Int { f(9) &+ 3 }
@inline(never) func take(_ user: ((Int) -> Int) -> Int) -> Int { user(plusOne) &+ 1 }
public func valueCaller() -> Int { take(passedAsValue) &+ passedAsValue(pick()) }
// N: one caller reads the function from a class field.
public final class Holder { var action: (Int) -> Int; public init(_ a: @escaping (Int) -> Int) { action = a } }
@inline(never) func fromField(_ f: (Int) -> Int) -> Int { f(10) &+ 4 }
public func fieldCaller(_ h: Holder) -> Int { fromField(h.action) &+ fromField(pick()) }
// N: one caller passes a function of another image.
@inline(never) func fromImport(_ f: (Double) -> Double) -> Double { f(11) + 1 }
@inline(never) func half(_ x: Double) -> Double { note(); return x / 2 }
public func importCaller() -> Double { fromImport(Foundation.sin) + fromImport(half) }
// N: one caller passes nil.
@inline(never) func optionalCall(_ f: ((Int) -> Int)?) -> Int { f?(12) ?? 0 }
public func nilCaller() -> Int { optionalCall(nil) &+ optionalCall(pick()) }
// N: dynamically replaceable.
@inline(never) dynamic func replaceable(_ f: (Int) -> Int) -> Int { f(13) &+ 5 }
public func replaceableCaller() -> Int { replaceable(pick()) }
// N: the function value is the ninth argument.
@inline(never) func ninth(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int, _ f: Int, _ g: Int, _ h: Int,
                          _ fn: (Int) -> Int) -> Int { fn(a &+ b &+ c &+ d &+ e &+ f &+ g &+ h) &+ 1 }
public func ninthCaller(_ k: Int) -> Int { ninth(k, 2, 3, 4, 5, 6, 7, 8, pick()) }
// The pair split between the last argument register and the stack.
@inline(never) func split(_ a: Int, _ b: Int, _ c: Int, _ d: Int, _ e: Int, _ f: Int, _ g: Int,
                          _ fn: (Int) -> Int) -> Int { fn(a &+ b &+ c &+ d &+ e &+ f &+ g) &+ 2 }
public func splitCaller(_ k: Int) -> Int { split(k, 2, 3, 4, 5, 6, 7, pick()) }

// N: 65 functions can arrive.
@inline(never) func crowd(_ f: (Int) -> Int) -> Int { f(14) &+ 6 }
@inline(never) func member0(_ x: Int) -> Int { x &+ seed &* 11 }
@inline(never) func member1(_ x: Int) -> Int { x &+ seed &* 14 }
@inline(never) func member2(_ x: Int) -> Int { x &+ seed &* 17 }
@inline(never) func member3(_ x: Int) -> Int { x &+ seed &* 20 }
@inline(never) func member4(_ x: Int) -> Int { x &+ seed &* 23 }
@inline(never) func member5(_ x: Int) -> Int { x &+ seed &* 26 }
@inline(never) func member6(_ x: Int) -> Int { x &+ seed &* 29 }
@inline(never) func member7(_ x: Int) -> Int { x &+ seed &* 32 }
@inline(never) func member8(_ x: Int) -> Int { x &+ seed &* 35 }
@inline(never) func member9(_ x: Int) -> Int { x &+ seed &* 38 }
@inline(never) func member10(_ x: Int) -> Int { x &+ seed &* 41 }
@inline(never) func member11(_ x: Int) -> Int { x &+ seed &* 44 }
@inline(never) func member12(_ x: Int) -> Int { x &+ seed &* 47 }
@inline(never) func member13(_ x: Int) -> Int { x &+ seed &* 50 }
@inline(never) func member14(_ x: Int) -> Int { x &+ seed &* 53 }
@inline(never) func member15(_ x: Int) -> Int { x &+ seed &* 56 }
@inline(never) func member16(_ x: Int) -> Int { x &+ seed &* 59 }
@inline(never) func member17(_ x: Int) -> Int { x &+ seed &* 62 }
@inline(never) func member18(_ x: Int) -> Int { x &+ seed &* 65 }
@inline(never) func member19(_ x: Int) -> Int { x &+ seed &* 68 }
@inline(never) func member20(_ x: Int) -> Int { x &+ seed &* 71 }
@inline(never) func member21(_ x: Int) -> Int { x &+ seed &* 74 }
@inline(never) func member22(_ x: Int) -> Int { x &+ seed &* 77 }
@inline(never) func member23(_ x: Int) -> Int { x &+ seed &* 80 }
@inline(never) func member24(_ x: Int) -> Int { x &+ seed &* 83 }
@inline(never) func member25(_ x: Int) -> Int { x &+ seed &* 86 }
@inline(never) func member26(_ x: Int) -> Int { x &+ seed &* 89 }
@inline(never) func member27(_ x: Int) -> Int { x &+ seed &* 92 }
@inline(never) func member28(_ x: Int) -> Int { x &+ seed &* 95 }
@inline(never) func member29(_ x: Int) -> Int { x &+ seed &* 98 }
@inline(never) func member30(_ x: Int) -> Int { x &+ seed &* 101 }
@inline(never) func member31(_ x: Int) -> Int { x &+ seed &* 104 }
@inline(never) func member32(_ x: Int) -> Int { x &+ seed &* 107 }
@inline(never) func member33(_ x: Int) -> Int { x &+ seed &* 110 }
@inline(never) func member34(_ x: Int) -> Int { x &+ seed &* 113 }
@inline(never) func member35(_ x: Int) -> Int { x &+ seed &* 116 }
@inline(never) func member36(_ x: Int) -> Int { x &+ seed &* 119 }
@inline(never) func member37(_ x: Int) -> Int { x &+ seed &* 122 }
@inline(never) func member38(_ x: Int) -> Int { x &+ seed &* 125 }
@inline(never) func member39(_ x: Int) -> Int { x &+ seed &* 128 }
@inline(never) func member40(_ x: Int) -> Int { x &+ seed &* 131 }
@inline(never) func member41(_ x: Int) -> Int { x &+ seed &* 134 }
@inline(never) func member42(_ x: Int) -> Int { x &+ seed &* 137 }
@inline(never) func member43(_ x: Int) -> Int { x &+ seed &* 140 }
@inline(never) func member44(_ x: Int) -> Int { x &+ seed &* 143 }
@inline(never) func member45(_ x: Int) -> Int { x &+ seed &* 146 }
@inline(never) func member46(_ x: Int) -> Int { x &+ seed &* 149 }
@inline(never) func member47(_ x: Int) -> Int { x &+ seed &* 152 }
@inline(never) func member48(_ x: Int) -> Int { x &+ seed &* 155 }
@inline(never) func member49(_ x: Int) -> Int { x &+ seed &* 158 }
@inline(never) func member50(_ x: Int) -> Int { x &+ seed &* 161 }
@inline(never) func member51(_ x: Int) -> Int { x &+ seed &* 164 }
@inline(never) func member52(_ x: Int) -> Int { x &+ seed &* 167 }
@inline(never) func member53(_ x: Int) -> Int { x &+ seed &* 170 }
@inline(never) func member54(_ x: Int) -> Int { x &+ seed &* 173 }
@inline(never) func member55(_ x: Int) -> Int { x &+ seed &* 176 }
@inline(never) func member56(_ x: Int) -> Int { x &+ seed &* 179 }
@inline(never) func member57(_ x: Int) -> Int { x &+ seed &* 182 }
@inline(never) func member58(_ x: Int) -> Int { x &+ seed &* 185 }
@inline(never) func member59(_ x: Int) -> Int { x &+ seed &* 188 }
@inline(never) func member60(_ x: Int) -> Int { x &+ seed &* 191 }
@inline(never) func member61(_ x: Int) -> Int { x &+ seed &* 194 }
@inline(never) func member62(_ x: Int) -> Int { x &+ seed &* 197 }
@inline(never) func member63(_ x: Int) -> Int { x &+ seed &* 200 }
@inline(never) func member64(_ x: Int) -> Int { x &+ seed &* 203 }
public func crowdCaller() -> Int {
    var f = member0
    if seed == 1 { f = member1 }
    if seed == 2 { f = member2 }
    if seed == 3 { f = member3 }
    if seed == 4 { f = member4 }
    if seed == 5 { f = member5 }
    if seed == 6 { f = member6 }
    if seed == 7 { f = member7 }
    if seed == 8 { f = member8 }
    if seed == 9 { f = member9 }
    if seed == 10 { f = member10 }
    if seed == 11 { f = member11 }
    if seed == 12 { f = member12 }
    if seed == 13 { f = member13 }
    if seed == 14 { f = member14 }
    if seed == 15 { f = member15 }
    if seed == 16 { f = member16 }
    if seed == 17 { f = member17 }
    if seed == 18 { f = member18 }
    if seed == 19 { f = member19 }
    if seed == 20 { f = member20 }
    if seed == 21 { f = member21 }
    if seed == 22 { f = member22 }
    if seed == 23 { f = member23 }
    if seed == 24 { f = member24 }
    if seed == 25 { f = member25 }
    if seed == 26 { f = member26 }
    if seed == 27 { f = member27 }
    if seed == 28 { f = member28 }
    if seed == 29 { f = member29 }
    if seed == 30 { f = member30 }
    if seed == 31 { f = member31 }
    if seed == 32 { f = member32 }
    if seed == 33 { f = member33 }
    if seed == 34 { f = member34 }
    if seed == 35 { f = member35 }
    if seed == 36 { f = member36 }
    if seed == 37 { f = member37 }
    if seed == 38 { f = member38 }
    if seed == 39 { f = member39 }
    if seed == 40 { f = member40 }
    if seed == 41 { f = member41 }
    if seed == 42 { f = member42 }
    if seed == 43 { f = member43 }
    if seed == 44 { f = member44 }
    if seed == 45 { f = member45 }
    if seed == 46 { f = member46 }
    if seed == 47 { f = member47 }
    if seed == 48 { f = member48 }
    if seed == 49 { f = member49 }
    if seed == 50 { f = member50 }
    if seed == 51 { f = member51 }
    if seed == 52 { f = member52 }
    if seed == 53 { f = member53 }
    if seed == 54 { f = member54 }
    if seed == 55 { f = member55 }
    if seed == 56 { f = member56 }
    if seed == 57 { f = member57 }
    if seed == 58 { f = member58 }
    if seed == 59 { f = member59 }
    if seed == 60 { f = member60 }
    if seed == 61 { f = member61 }
    if seed == 62 { f = member62 }
    if seed == 63 { f = member63 }
    if seed == 64 { f = member64 }
    return crowd(f)
}

// MARK: returned function values

@inline(never) func twoReturns(_ k: Int) -> (Int) -> Int {
    if k > 5 { note(); return plusOne }
    note(); note(); total &+= k; return timesTwo
}
@inline(never) func selected(_ k: Int) -> (Int) -> Int { if k > 2 { return minusThree }; return xorFour }
@inline(never) func tailMaker(_ k: Int) -> (Int) -> Int { note(); return selected(k &+ 1) }
@inline(never) func identity(_ f: @escaping (Int) -> Int) -> (Int) -> Int { note(); return f }
// N: the two arms meet before one return.
@inline(never) func merged(_ k: Int) -> (Int) -> Int {
    var f = plusOne
    if k > 3 { note(); f = timesTwo }
    note()
    return f
}
// N: a maker with a jump table.
@inline(never) func switched(_ k: Int) -> (Int) -> Int {
    switch k {
    case 0: return plusOne
    case 1: return timesTwo
    case 2: return minusThree
    case 3: return xorFour
    case 4: note(); return plusOne
    case 5: note(); note(); return timesTwo
    default: total &+= k; return minusThree
    }
}
// N: a maker that returns nil on one path.
@inline(never) func sometimes(_ k: Int) -> ((Int) -> Int)? { if k > 1 { return plusOne }; return nil }
// N: a maker that ends in a trap.
@inline(never) func trapping(_ k: Int) -> (Int) -> Int { if k > 1 { return xorFour }; fatalError("no") }
@inline(never) func captured(_ k: Int) -> (Int) -> Int { { x in x &+ k } }

public func makerCallers(_ k: Int) -> Int {
    var t = twoReturns(k)(1)
    t &+= selected(k)(2)
    t &+= tailMaker(k)(3)
    t &+= thick(selected(k &+ 7))
    t &+= identity(plusOne)(4)
    t &+= merged(k)(5)
    t &+= switched(k)(6)
    if let f = sometimes(k) { t &+= f(7) }
    t &+= trapping(k)(8)
    t &+= captured(k)(9)
    return t
}

// MARK: where a pair is stored or returned

public struct Pair { var first: (Int) -> Int; var second: (Int) -> Int }
@inline(never) func makePair(_ k: Int) -> Pair { Pair(first: pickCaptured(k), second: pick()) }
@inline(never) func structField(_ p: Pair) -> Int { p.first(1) &+ p.second(2) }
@inline(never) func classField(_ h: Holder) -> Int { h.action(3) &+ 1 }
@inline(never) func element(_ all: [(Int) -> Int]) -> Int { all[seed](4) &+ 1 }
nonisolated(unsafe) var global: (Int) -> Int = plusOne
@inline(never) func fromGlobal() -> Int { global(5) &+ 1 }
public func setGlobal(_ k: Int) { global = pickCaptured(k) }
@inline(never) func varBox(_ k: Int) -> () -> Int {
    var f = pickCaptured(k)
    let change = { f = pick() }
    change()
    return { f(6) &+ 1 }
}
@inline(never) func twoCalls(_ k: Int) -> Int { let f = pickCaptured(k); return f(1) &+ f(2) &+ f(k) }
public func storedShapes(_ k: Int) -> Int {
    let p = makePair(k)
    return structField(p) &+ classField(Holder(p.first)) &+ element([p.first, p.second, p.first, p.second])
        &+ fromGlobal() &+ varBox(k)() &+ twoCalls(k)
}

// MARK: conventions

public struct Big { var a, b, c, d, e: Int }
public func genericArgument<T>(_ f: (T) -> T, _ x: T) -> T { f(f(x)) }
public func genericResult<R>(_ f: () -> R) -> R { f() }
public func largeResult(_ f: (Int) -> Big) -> Int { let r = f(1); return r.a &+ r.e }
public func inoutArgument(_ f: (inout Int) -> Void, _ x: Int) -> Int { var y = x; f(&y); return y }
public func doubles(_ f: (Double) -> Double, _ x: Double) -> Double { f(x) + 1 }
public func specialized(_ x: Int) -> Int { genericArgument({ $0 &+ seed }, x) &+ genericResult({ seed &+ 2 }) }

public struct Callback { var fn: @convention(c) (UnsafeMutableRawPointer) -> Void; var data: UnsafeMutableRawPointer }
public struct Holding { var a: Int; var b: Int; var fn: @convention(c) (UnsafeMutableRawPointer) -> Void }
public struct CPair { var cb: @convention(c) (Int) -> Void; var o: Obj }
// N: a C pointer whose neighbour is the object of a later method call.
public func before(_ cb: @convention(c) () -> Void, _ o: Obj) { o.poke(); cb() }
public func after(_ cb: @convention(c) () -> Void, _ o: Obj) { cb(); o.poke() }
public func between(_ cb: @convention(c) (Int) -> Void, _ o: Obj) { cb(1); cb(2); o.poke() }
public func field(_ p: CPair) { p.cb(1); p.o.poke() }
public func fieldLater(_ p: CPair) { p.o.poke(); p.cb(2) }
public func branchArms(_ c: Bool, _ cb: @convention(c) () -> Void, _ o: Obj) { if c { cb() } else { o.poke() } }
public func extended(_ cb: @convention(c) () -> Void, _ o: Obj) { withExtendedLifetime(o) { cb() } }
public func extendedSwift(_ f: () -> Void, _ o: Obj) { withExtendedLifetime(o) { f() } }
// N: thin pointers have no context.
public func thinThen(_ t: @convention(thin) () -> Void, _ o: Obj) { t(); o.poke() }
public func thinValue(_ t: @convention(thin) (Int) -> Int, _ x: Int) -> Int { t(x) &+ 1 }
public func cValue(_ f: @convention(c) (Int) -> Int, _ x: Int) -> Int { f(x) &+ 1 }
// N: C {callback, userdata}: the user data goes in x0 and is kept over another call.
public func userData(_ c: UnsafeMutablePointer<Callback>) { let v = c.pointee; note(); v.fn(v.data); note(); v.fn(v.data) }
public func userArguments(_ fn: @convention(c) (UnsafeMutableRawPointer) -> Void, _ d: UnsafeMutableRawPointer) {
    note(); fn(d); fn(d); note()
}
// N: a C function pointer at offset 16 of an object that is its argument, the form of a block.
public func likeBlock(_ p: UnsafeMutablePointer<Holding>) { p.pointee.fn(UnsafeMutableRawPointer(p)) }
// A block, copied and called.
nonisolated(unsafe) var keptBlock: (@convention(block) (Int) -> Int)? = nil
public func blockArgument(_ f: @escaping @convention(block) (Int) -> Int, _ x: Int) -> Int {
    keptBlock = f
    note()
    return f(x) &+ 1
}

// MARK: effects

public struct Failure: Error { var v: Int }
@inline(never) func failing(_ x: Int) throws -> Int { if x > seed { throw Failure(v: x) }; return x }
public func caught(_ f: (Int) throws -> Int, _ x: Int) -> Int { do { return try f(x) } catch { return -1 } }
public func rethrown(_ f: (Int) throws -> Int, _ x: Int) rethrows -> Int { try f(x) &+ 1 }
public func typedThrows(_ f: (Int) throws(Failure) -> Int, _ x: Int) -> Int {
    do { return try f(x) } catch { return error.v }
}
@inline(never) func throwingCaller(_ f: (Int) throws -> Int) -> Int { (try? f(1)) ?? 2 }
public func throwingCallers() -> Int { throwingCaller(failing) }

// MARK: async

public func asyncLeaf(_ x: Int) async -> Int { x &+ seed }
@inline(never) func pause(_ x: Int) async -> Int { await Task.yield(); return x &+ 1 }
public func asyncAfterWait(_ x: Int) async -> Int { let a = await pause(x); return await pause(a) &+ x }
public func asyncArgument(_ f: (Int) async -> Int, _ x: Int) async -> Int { await f(x) &+ 1 }
public func asyncThrowingArgument(_ f: (Int) async throws -> Int, _ x: Int) async -> Int {
    (try? await f(x)) ?? 0
}
public func asyncLocal(_ k: Int) async -> Int {
    let f: (Int) async -> Int = { x in await Task.yield(); return x &+ k }
    let g: (Int) async -> Int = { $0 &* 2 }
    var t = await asyncArgument(f, k)
    t &+= await asyncArgument(g, k)
    t &+= await f(t)
    t &+= await g(t)
    return t
}
@Sendable func background() async { note(); await Task.yield(); note() }
public func detached() async {
    let task = Task.detached(operation: background)
    await background()
    await task.value
}
