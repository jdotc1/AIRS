// Tail calls of functions that hold, by chance, a word that could be an address inside them, so that no rule takes
// their `BR` and only the assumption `brIsTailCall` states its row (slot calls contract §8.1). The many globals and the
// literal, whose pages and page offsets the code forms apart, are what make such a word. An executable.

struct Block { var a = 1, b = 2, c = 3, d = 4, e = 5, f = 6, g = 7, h = 8, i = 9, j = 10, k = 11, l = 12
    var m = 13, n = 14, o = 15, p = 16, q = 17, r = 18, s = 19, t = 20, u = 21, v = 22, w = 23, x = 24 }
nonisolated(unsafe) var pad0 = Block()
nonisolated(unsafe) var pad1 = Block()
nonisolated(unsafe) var pad2 = Block()
nonisolated(unsafe) var pad3 = Block()
nonisolated(unsafe) var pad4 = Block()
nonisolated(unsafe) var pad5 = Block()
nonisolated(unsafe) var pad6 = Block()
nonisolated(unsafe) var pad7 = Block()
nonisolated(unsafe) var pad8 = Block()
nonisolated(unsafe) var pad9 = Block()
nonisolated(unsafe) var pad10 = Block()
nonisolated(unsafe) var pad11 = Block()
nonisolated(unsafe) var pad12 = Block()
nonisolated(unsafe) var pad13 = Block()
nonisolated(unsafe) var pad14 = Block()
nonisolated(unsafe) var pad15 = Block()
nonisolated(unsafe) var pad16 = Block()
nonisolated(unsafe) var pad17 = Block()
nonisolated(unsafe) var pad18 = Block()
nonisolated(unsafe) var pad19 = Block()
nonisolated(unsafe) var pad20 = Block()
nonisolated(unsafe) var pad21 = Block()

@inline(never) func touch(_ p: UnsafeMutablePointer<Int>) { p.pointee &+= 1 }
@inline(never) func use(_ s: String) { if s.utf8.count == 0 { pad0.a += 1 } }

typealias Action = @convention(c) (Int) -> Void
final class Holder { var action: Action; init(_ action: @escaping Action) { self.action = action } }

// A function pointer loaded from a field: no dispatch table, so no reading names a target.
@inline(never) func field(_ holder: Holder, _ count: Int) {
    for index in 0..<count { pad3.a &+= index }
    touch(&pad0.a)
    touch(&pad2.a)
    touch(&pad4.a)
    touch(&pad6.a)
    touch(&pad8.a)
    touch(&pad10.a)
    touch(&pad12.a)
    touch(&pad14.a)
    touch(&pad16.a)
    touch(&pad18.a)
    touch(&pad20.a)
    use("a literal that is long enough to be a pointer to its bytes in the text")
    holder.action(count)
}

// A class method of `self`, last.
class Base {
    @inline(never) func step(_ count: Int) { pad7.a &+= count }
    @inline(never) final func run(_ count: Int) {
    touch(&pad0.a)
    touch(&pad2.a)
    touch(&pad4.a)
    touch(&pad6.a)
    touch(&pad8.a)
    touch(&pad10.a)
    touch(&pad12.a)
    touch(&pad14.a)
    touch(&pad16.a)
    touch(&pad18.a)
    touch(&pad20.a)
    use("a literal that is long enough to be a pointer to its bytes in the text")
        step(count)
    }
}
final class Derived: Base { @inline(never) override func step(_ count: Int) { pad9.a &+= count } }

// A requirement called last through the witness table of a generic parameter.
protocol Sink { func take(_ value: Int) }
struct Taker: Sink { var base: Int; @inline(never) func take(_ value: Int) { pad11.a &+= value + base } }
extension Sink {
    @_semantics("optimize.sil.specialize.generic.never")
    @inline(never) func relay(_ value: Int) {
    touch(&pad0.a)
    touch(&pad2.a)
    touch(&pad4.a)
    touch(&pad6.a)
    touch(&pad8.a)
    touch(&pad10.a)
    touch(&pad12.a)
    touch(&pad14.a)
    touch(&pad16.a)
    touch(&pad18.a)
    touch(&pad20.a)
    use("a literal that is long enough to be a pointer to its bytes in the text")
        take(value)
    }
}

// A value witness called last.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func move<T>(_ values: UnsafeMutablePointer<T>) {
    touch(&pad0.a)
    touch(&pad2.a)
    touch(&pad4.a)
    touch(&pad6.a)
    touch(&pad8.a)
    touch(&pad10.a)
    touch(&pad12.a)
    touch(&pad14.a)
    touch(&pad16.a)
    touch(&pad18.a)
    touch(&pad20.a)
    use("a literal that is long enough to be a pointer to its bytes in the text")
    values.pointee = values[1]
}

@main struct Program {
    static func main() {
        let count = CommandLine.arguments.count
        let holder = Holder({ pad5.a &+= $0 })
        field(holder, count)
        let object: Base = count > 5 ? Derived() : Base()
        object.run(count)
        Taker(base: count).relay(count)
        let values = UnsafeMutablePointer<Holder>.allocate(capacity: 2)
        values.initialize(repeating: holder, count: 2)
        move(values)
        print(pad0.a, pad3.a, pad5.a, pad7.a, pad9.a, pad11.a)
    }
}
