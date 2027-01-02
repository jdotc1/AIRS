// A scene that uses the drawing library and has protocols of its own.
import Protocols

public protocol Painter {
    func paint(_ x: Int) -> Int
    var layer: Int { get set }
    static func blank() -> Self
    init(seed: Int)
}

public protocol Fader: Painter {
    func fade(_ amount: Int) -> Int
}

protocol Surface: AnyObject {
    func clear() -> Int
    var depth: Int { get set }
}

public protocol Plugin {
    func run(_ x: Int) -> Int
    func stop() throws -> Int
    func sync(_ x: Int) async throws -> Int
}

public protocol Palette {
    associatedtype Brush: Painter
    var brush: Brush { get }
    func mix(_ a: Int) -> Int
}

public protocol Step {
    func advance(_ x: Int) -> Int
}

extension Painter {
    @inline(never) func twice(_ x: Int) -> Int {
        paint(paint(x))
    }
    @inline(never) func restack(_ x: Int) -> Int {
        var copy = Self(seed: x)
        copy.layer &+= layer
        return copy.paint(x) &+ Self.blank().paint(x)
    }
}

extension Fader {
    @inline(never) func paintFaded(_ x: Int) -> Int {
        fade(paint(x)) &+ layer
    }
}

extension Step {
    @inline(never) func thrice(_ x: Int) -> Int {
        var y = x
        for _ in 0..<3 { y = advance(y) }
        return y
    }
}

struct Ink: Fader {
    var layer: Int
    init(seed: Int) { layer = seed }
    static func blank() -> Ink { Ink(seed: 0) }
    @inline(never) func paint(_ x: Int) -> Int { x &+ layer }
    @inline(never) func fade(_ amount: Int) -> Int { amount &>> 1 }
}

struct Chalk: Fader {
    var layer: Int
    init(seed: Int) { layer = seed &* 2 }
    static func blank() -> Chalk { Chalk(seed: 1) }
    @inline(never) func paint(_ x: Int) -> Int { x &* layer }
    @inline(never) func fade(_ amount: Int) -> Int { amount &>> 2 }
}

class Board {
    var writes = 0
    @inline(never) func touch() -> Int { writes &+= 1; return writes }
}

final class Canvas: Board, Surface {
    var depth = 1
    @inline(never) func clear() -> Int { depth &* 3 }
}

final class Wall: Board, Surface {
    var depth = 5
    @inline(never) func clear() -> Int { depth &* 7 }
}

public struct Echo: Plugin {
    public init() {}
    @inline(never) public func run(_ x: Int) -> Int { x }
    @inline(never) public func stop() throws -> Int { 0 }
    @inline(never) public func sync(_ x: Int) async throws -> Int { x &+ 1 }
}

public final class Relay: Plugin {
    var seen = 0
    public init() {}
    @inline(never) public func run(_ x: Int) -> Int { seen &+= x; return seen }
    @inline(never) public func stop() throws -> Int { if seen < 0 { throw Failure() }; return seen }
    @inline(never) public func sync(_ x: Int) async throws -> Int { x &+ seen }
}

struct Warm: Palette {
    var brush = Ink(seed: 3)
    @inline(never) func mix(_ a: Int) -> Int { a &+ 9 }
}

struct Cold: Palette {
    var brush = Chalk(seed: 4)
    @inline(never) func mix(_ a: Int) -> Int { a &- 9 }
}

struct Up: Step {
    @inline(never) func advance(_ x: Int) -> Int { x &+ 1 }
}

struct Down: Step {
    @inline(never) func advance(_ x: Int) -> Int { x &- 1 }
}

struct Stack<Base> {
    var base: Base
}

extension Stack: Step where Base: Step {
    @inline(never) func advance(_ x: Int) -> Int { base.advance(base.advance(x)) }
}

struct Hexagon: Shape {
    var scale = 1
    var side: Int
    init(side: Int) { self.side = side }
    static var sides: Int { 6 }
    static func unit() -> Hexagon { Hexagon(side: 1) }
    @inline(never) func area() -> Int { side &* side &* 2 }
    @inline(never) func perimeter() -> Int { side &* 6 }
}

// Existentials.

@inline(never) public func paintOne(_ p: any Painter) -> Int {
    p.paint(1) &+ p.layer
}
@inline(never) public func repaint(_ p: inout any Painter) {
    bump(&p.layer)
}
@inline(never) public func fadeOne(_ f: any Fader) -> Int {
    f.fade(f.paint(8))
}
@inline(never) func clearSurface(_ s: any Surface) -> Int {
    let before = s.clear()
    s.depth &+= 1
    return before &+ s.clear()
}
@inline(never) func clearBoard(_ s: any Board & Surface) -> Int {
    s.touch() &+ s.clear() &+ s.depth
}
@inline(never) public func paintAndStep(_ v: any Painter & Step) -> Int {
    v.advance(v.paint(2))
}
@inline(never) public func runPlugin(_ p: any Plugin) throws -> Int {
    let a = p.run(3)
    return try p.stop() &+ a
}
@inline(never) func labelPair(_ a: any Named & Surface) -> Int {
    a.label() &+ a.clear()
}

// Generic constraints.

@inline(never) public func paintGeneric<P: Painter>(_ p: P, _ x: Int) -> Int {
    p.paint(x) &+ P.blank().layer
}
@inline(never) func paintSeveral<P: Painter & Step, S: Surface>(_ p: P, _ s: S) -> Int {
    let a = p.paint(s.clear())
    return p.advance(a) &+ s.depth
}
@inline(never) public func fadeGeneric<F: Fader>(_ f: F) -> Int {
    f.paint(4) &+ f.fade(5)
}
@inline(never) public func paletteUse<P: Palette>(_ p: P) -> Int {
    let brush = p.brush
    return p.mix(brush.paint(1)) &+ P.Brush.blank().paint(2)
}
@inline(never) public func advanceGeneric<S: Step>(_ s: S, _ x: Int) -> Int {
    s.advance(x)
}
@inline(never) public func stacked<S: Step>(_ s: S) -> Int {
    advanceGeneric(Stack(base: s), 5)
}
@inline(never) public func makePainter<P: Painter>(_ type: P.Type, _ seed: Int) -> Int {
    P(seed: seed).paint(seed)
}

// Tables handed on, kept, captured and chosen.

@inline(never) func hop3(_ s: some Step, _ x: Int) -> Int { s.advance(x) }
@inline(never) func hop2(_ s: some Step, _ x: Int) -> Int { hop3(s, x &+ 1) &+ 1 }
@inline(never) public func hop1(_ s: some Step, _ x: Int) -> Int { hop2(s, x &+ 1) &+ 1 }

@inline(never) func opaqueWork(_ x: Int) -> Int { x &* 31 }

@inline(never) public func keptOverCall(_ s: any Step, _ x: Int) -> Int {
    let y = opaqueWork(x)
    let z = s.advance(y)
    return s.advance(opaqueWork(z))
}
@inline(never) public func keptGeneric<S: Step>(_ s: S, _ x: Int) -> Int {
    var total = 0
    for i in 0..<x {
        total &+= s.advance(opaqueWork(i))
    }
    return total
}
@inline(never) func apply(_ body: () -> Int) -> Int { body() &+ body() }
@inline(never) public func captured(_ s: any Step, _ x: Int) -> Int {
    apply { s.advance(x) }
}
@inline(never) public func capturedGeneric<S: Step>(_ s: S, _ x: Int) -> Int {
    apply { s.advance(x) }
}
@inline(never) public func later<S: Step>(_ s: S) -> (Int) -> Int {
    { s.advance($0) }
}
@inline(never) public func chain(_ steps: [any Step], _ x: Int) -> Int {
    steps.reduce(x) { $1.advance($0) }
}
@inline(never) public func walk(_ steps: [any Step], _ x: Int) -> Int {
    var y = x
    for step in steps {
        y = step.advance(y)
    }
    return y
}
@inline(never) public func choose(_ flag: Bool, _ a: any Step, _ b: any Step) -> Int {
    let s = flag ? a : b
    return s.advance(7)
}
@inline(never) func chooseKnown(_ flag: Bool) -> Int {
    let s: any Step = flag ? Up() : Down()
    return keptOverCall(s, 2) &+ s.advance(11)
}

// Async.

@inline(never) func pause(_ x: Int) async -> Int {
    await Task.yield()
    return x
}
@inline(never) public func acrossAwait<S: Step>(_ s: S, _ x: Int) async -> Int {
    let a = await pause(x)
    let b = s.advance(a)
    let c = await pause(b)
    return s.advance(c)
}
@inline(never) public func acrossAwaitExistential(_ s: any Step, _ x: Int) async -> Int {
    let a = await pause(x)
    return s.advance(a)
}
@inline(never) public func syncPlugin(_ p: any Plugin) async throws -> Int {
    let a = try await p.sync(1)
    return try await p.sync(a) &+ p.run(a)
}
@inline(never) public func syncGeneric<P: Plugin>(_ p: P) async throws -> Int {
    try await p.sync(2)
}

// The library's protocols, over the module border.

@inline(never) public func libraryArea(_ s: any Shape) -> Int {
    s.area() &+ s.perimeter() &+ type(of: s).sides
}
@inline(never) public func libraryGrow<S: Shape>(_ s: inout S) {
    bump(&s.scale)
    s.grow()
}
@inline(never) public func libraryLoad(_ l: any Loader) async throws -> Int {
    let a = await l.load(3)
    return try await l.fetch(l.check(a))
}

public func drive(_ n: Int, _ plugin: any Plugin) async throws -> Int {
    var painter: any Painter = n > 0 ? Ink(seed: n) : Chalk(seed: n)
    repaint(&painter)
    var total = paintOne(painter) &+ fadeOne(Ink(seed: n)) &+ fadeOne(Chalk(seed: n))
    total &+= painter.twice(n) &+ painter.restack(n) &+ Ink(seed: n).paintFaded(n) &+ Chalk(seed: 1).paintFaded(n)
    let surface: any Surface = n > 1 ? Canvas() : Wall()
    total &+= clearSurface(surface) &+ clearBoard(n > 2 ? Canvas() : Wall())
    total &+= paintGeneric(Ink(seed: n), n) &+ paintGeneric(Chalk(seed: n), n)
    total &+= fadeGeneric(Ink(seed: n)) &+ fadeGeneric(Chalk(seed: n))
    total &+= paletteUse(Warm()) &+ paletteUse(Cold()) &+ stacked(Up()) &+ stacked(Down())
    total &+= makePainter(Ink.self, n) &+ makePainter(Chalk.self, n)
    total &+= Up().thrice(n) &+ Down().thrice(n) &+ hop1(Up(), n) &+ hop1(Down(), n)
    total &+= chooseKnown(n > 3) &+ choose(n > 4, Up(), Down()) &+ chain([Up(), Down()], n) &+ walk([Down(), Up()], n)
    total &+= captured(Up(), n) &+ captured(Down(), n) &+ capturedGeneric(Up(), n) &+ later(Down())(n)
    total &+= keptGeneric(Up(), n) &+ keptGeneric(Down(), n)
    total &+= try runPlugin(plugin)
    total &+= await acrossAwait(Up(), n)
    total &+= await acrossAwaitExistential(Down(), n)
    total &+= try await syncPlugin(plugin)
    total &+= try await syncGeneric(Echo())
    total &+= libraryArea(Hexagon(side: n)) &+ libraryArea(Square(side: n))
    var hexagon = Hexagon(side: n)
    libraryGrow(&hexagon)
    total &+= totalArea([hexagon, Circle(side: n), Framed(Hexagon(side: 2))])
    total &+= rebuild(Hexagon.self, side: n) &+ rebuild(Framed<Hexagon>.self, side: n)
    total &+= largest(Row([hexagon])) &+ report(Census(), n)
    var adder = Adder()
    fill(&adder, from: hexagon)
    var sink: any Sink = Maximum()
    total &+= drain(&sink, [n, total]) &+ adder.total
    return total
}

struct Count: Summary {
    var n: Int
    @inline(never) func value() -> Int { n &* 2 }
}

struct Census: Visitor {
    @inline(never) func visit(_ side: Int) -> Count { Count(n: side) }
}
