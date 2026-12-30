// Uses the resilient library across the module boundary. Compiled only, never run.
import Library

public final class Runner: OpenBase {
    var fixed: Fixed?
    var flexible: Flexible?
    var choice: FlexibleChoice = .neither
    var crate: Crate<Flexible>?
    var registry: Registry<String>?
    override public func run() {}
    override public var title: String { "runner" }
}

public class Intermediate: OpenBase {
    var extra: Flexible?
}

public final class Terminal: Intermediate {
    var last: Int = 0
    override public func finish(_ code: Int) -> Int { code + last }
}

public class GenericRunner<Value>: GenericOpen<Value> {
    var spare: Crate<Value>?
    override public func refresh() {}
}

public final class NumberRunner: GenericOpen<Int> {
    var scale: Int = 1
}

public struct Adapter: Plugin {
    var source: Flexible
    public func produce() -> Flexible { source }
}

public struct Wrapper<Value>: Plugin {
    var value: Value
    public func produce() -> Crate<Value> { Crate(item: value) }
    public func name() -> String { "wrapper" }
}

public final class Collector: Sink {
    var total: Int = 0
    public func accept(_ value: Int) { total += value }
}

public struct Unseen {
    var one: Veiled.Output?
    var list: [Veiled.Output]
}

public struct Fields {
    var fixed: Fixed
    var flexible: Flexible
    var fixedChoice: FixedChoice
    var flexibleChoice: FlexibleChoice
    var crate: Crate<Fixed>
    var fixedCrate: FixedCrate<Flexible>
    var nested: Crate<Crate<Int>>
    var registry: Registry<Int>
    var closed: ClosedBase
    var base: OpenBase
    var sinks: [any Sink]
    var plugin: any Plugin
}

extension Crate {
    public struct Ticket {
        var number: Int
        var item: Item
    }
}

extension Flexible {
    public struct Detail {
        var fixed: Fixed
        var mode: Mode
    }
    public enum Mode { case on, off }
}

public struct Holder {
    var ticket: Crate<Int>.Ticket?
    var detail: Flexible.Detail?
    var mode: Flexible.Mode
}
