// Value witnesses that the async context keeps beside an object: the destroy witness of a resilient value is
// loaded before a suspension and used behind it, and the slot behind it in the context holds an object that has
// nothing to do with it. Both words are loaded from the context, so the two look like the function and the
// context of a function value. The functions with "kept" in their name hold a real function value there.
// Compiled and read as data, never run.
import Foundation

public final class Token: @unchecked Sendable {
    public var n: Int
    public init(_ n: Int) { self.n = n }
    deinit { }
}
public final class Holder: @unchecked Sendable {
    public var step: @Sendable (Int) -> Int
    public init(_ step: @escaping @Sendable (Int) -> Int) { self.step = step }
}

@inline(never) public func pause() async { await Task.yield() }
@inline(never) public func make(_ n: Int) -> Token { Token(n) }
@inline(never) public func use(_ token: Token) { token.n &+= 1 }
@inline(never) public func day(_ n: Int) -> Date { Date(timeIntervalSince1970: Double(n)) }
@inline(never) public func place(_ n: Int) -> URL { URL(fileURLWithPath: "/\(n)") }
@inline(never) public func see(_ day: Date) { }
@inline(never) public func see(_ place: URL) { }
@inline(never) public func see(_ n: Int) { }

// The two words are near the start of the context: one instruction loads both.
public func near(_ n: Int) async {
    see(day(n))
    let token = make(n)
    await pause()
    see(day(n &+ 1))
    use(token)
    await pause()
    see(day(n &+ 2))
}

// 64 objects come first in the context, so the two words lie behind the reach of a load of two registers,
// and two single loads read them.
public func far(_ n: Int) async {
    let t0 = make(n &+ 0); let t1 = make(n &+ 1); let t2 = make(n &+ 2); let t3 = make(n &+ 3)
    let t4 = make(n &+ 4); let t5 = make(n &+ 5); let t6 = make(n &+ 6); let t7 = make(n &+ 7)
    let t8 = make(n &+ 8); let t9 = make(n &+ 9); let t10 = make(n &+ 10); let t11 = make(n &+ 11)
    let t12 = make(n &+ 12); let t13 = make(n &+ 13); let t14 = make(n &+ 14); let t15 = make(n &+ 15)
    let t16 = make(n &+ 16); let t17 = make(n &+ 17); let t18 = make(n &+ 18); let t19 = make(n &+ 19)
    let t20 = make(n &+ 20); let t21 = make(n &+ 21); let t22 = make(n &+ 22); let t23 = make(n &+ 23)
    let t24 = make(n &+ 24); let t25 = make(n &+ 25); let t26 = make(n &+ 26); let t27 = make(n &+ 27)
    let t28 = make(n &+ 28); let t29 = make(n &+ 29); let t30 = make(n &+ 30); let t31 = make(n &+ 31)
    let t32 = make(n &+ 32); let t33 = make(n &+ 33); let t34 = make(n &+ 34); let t35 = make(n &+ 35)
    let t36 = make(n &+ 36); let t37 = make(n &+ 37); let t38 = make(n &+ 38); let t39 = make(n &+ 39)
    let t40 = make(n &+ 40); let t41 = make(n &+ 41); let t42 = make(n &+ 42); let t43 = make(n &+ 43)
    let t44 = make(n &+ 44); let t45 = make(n &+ 45); let t46 = make(n &+ 46); let t47 = make(n &+ 47)
    let t48 = make(n &+ 48); let t49 = make(n &+ 49); let t50 = make(n &+ 50); let t51 = make(n &+ 51)
    let t52 = make(n &+ 52); let t53 = make(n &+ 53); let t54 = make(n &+ 54); let t55 = make(n &+ 55)
    let t56 = make(n &+ 56); let t57 = make(n &+ 57); let t58 = make(n &+ 58); let t59 = make(n &+ 59)
    let t60 = make(n &+ 60); let t61 = make(n &+ 61); let t62 = make(n &+ 62); let t63 = make(n &+ 63)
    see(place(n))
    let token = make(n)
    let other = make(n &+ 1)
    await pause()
    see(place(n &+ 2))
    use(token)
    await pause()
    use(other)
    see(place(n &+ 3))
    use(t0); use(t1); use(t2); use(t3)
    use(t4); use(t5); use(t6); use(t7)
    use(t8); use(t9); use(t10); use(t11)
    use(t12); use(t13); use(t14); use(t15)
    use(t16); use(t17); use(t18); use(t19)
    use(t20); use(t21); use(t22); use(t23)
    use(t24); use(t25); use(t26); use(t27)
    use(t28); use(t29); use(t30); use(t31)
    use(t32); use(t33); use(t34); use(t35)
    use(t36); use(t37); use(t38); use(t39)
    use(t40); use(t41); use(t42); use(t43)
    use(t44); use(t45); use(t46); use(t47)
    use(t48); use(t49); use(t50); use(t51)
    use(t52); use(t53); use(t54); use(t55)
    use(t56); use(t57); use(t58); use(t59)
    use(t60); use(t61); use(t62); use(t63)
}

// A function value out of a class instance that lives over a suspension and is then only called.
public func kept(_ holder: Holder, _ n: Int) async {
    let step = holder.step
    await pause()
    see(step(n))
    await pause()
    see(step(n &+ 1))
}

// The same beside a value whose destroy witness the context keeps.
public func keptBeside(_ holder: Holder, _ n: Int) async {
    see(day(n))
    let step = holder.step
    await pause()
    see(step(n))
    see(day(n &+ 1))
    await pause()
    see(step(n &+ 1))
    see(day(n &+ 2))
}

// A coroutine keeps values in its frame in the same way. The rest of it, behind the yield, gets the frame through
// the buffer, and reads what it needs to destroy the value from there, beside the object.
public final class Shelf: @unchecked Sendable {
    public var token: Token
    public var count: Int
    public init(_ token: Token) { self.token = token; count = 0 }
    public var held: Int {
        _read {
            let when = day(count)
            let token = make(count)
            yield count
            see(when)
            see(day(count &+ 1))
            use(token)
        }
    }
}
