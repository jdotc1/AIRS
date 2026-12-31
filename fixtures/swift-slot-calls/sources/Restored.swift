// Functions that put an object of their own into the context register for a method call and give the register
// back before they return, and calls that follow them.

public nonisolated(unsafe) var tally = 0

@inline(never) func tripled(_ x: Int) -> Int { x &* 3 }

final class Ledger {
    var sum: Int
    init(_ sum: Int) { self.sum = sum }
    @inline(never) @_optimize(none) final func record(_ k: Int) { sum &+= k }
    // Its own method is called with the same object, after two calls.
    @inline(never) final func enter(_ k: Int) {
        let first = tripled(k)
        let second = tripled(first &+ 7)
        record(first ^ second)
    }
}

// Another object takes the register for its method, then the register is given back and the own method is
// reached by a jump.
final class Journal {
    let ledger: Ledger
    var marks = 0
    init(_ ledger: Ledger) { self.ledger = ledger }
    @inline(never) @_optimize(none) final func mark(_ k: Int) { marks &+= k }
    @inline(never) final func post(_ k: Int) {
        ledger.record(tripled(k))
        mark(k)
    }
}

// The closure's context is in the register on entry; the object that it captured takes its place for `record`.
@inline(never) func recorder(_ ledger: Ledger) -> (Int) -> Void {
    { k in
        let first = tripled(k)
        let second = tripled(first &+ 7)
        ledger.record(first ^ second)
    }
}
@inline(never) func counter(_ ledger: Ledger) -> (Int) -> Void {
    { k in
        let first = tripled(k &+ 1)
        let second = tripled(first &+ 5)
        ledger.record(first &+ second)
    }
}

@inline(never) func visit(_ body: (Int) -> Void) { body(1); tally &+= 1 }

// A method call that restores the register, and then C function pointers, which take no context.
@inline(never) func report(_ done: @convention(c) (Int) -> Void, _ ledger: Ledger) {
    ledger.enter(5)
    let journal = Journal(ledger)
    journal.post(4)
    tally &+= journal.marks
    done(6)
    done(7)
    tally &+= 1
}

public func run(_ n: Int, _ done: @convention(c) (Int) -> Void) -> Int {
    let ledger = Ledger(n)
    visit(recorder(ledger))
    visit(counter(ledger))
    report(done, ledger)
    return ledger.sum
}
