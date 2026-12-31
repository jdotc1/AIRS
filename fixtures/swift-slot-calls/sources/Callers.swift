// What the callers of internal functions pass. An executable: every function here is entered only from
// inside the image, unless its comment says otherwise. Compiled and read as data, never run.

nonisolated(unsafe) var total = 0
nonisolated(unsafe) var seed = CommandLine.arguments.count

@inline(never) func note(_ value: Int) { total &+= value }

// MARK: - Protocols and types

protocol Speaker {
    func speak() -> Int
    static func volume() -> Int
}
protocol Weigher {
    func weigh() -> Int
}

struct Reed: Speaker, Weigher {
    var pitch = seed
    @inline(never) func speak() -> Int { note(1); return pitch }
    @inline(never) static func volume() -> Int { note(2); return 2 }
    @inline(never) func weigh() -> Int { note(3); return pitch &+ 3 }
}
final class Horn: Speaker, Weigher {
    var pitch = seed &+ 4
    @inline(never) func speak() -> Int { note(4); return pitch }
    @inline(never) static func volume() -> Int { note(5); return 5 }
    @inline(never) func weigh() -> Int { note(6); return pitch &* 6 }
}
enum Bell: Speaker, Weigher {
    case low, high(Int)
    @inline(never) func speak() -> Int { note(7); return 7 }
    @inline(never) static func volume() -> Int { note(8); return 8 }
    @inline(never) func weigh() -> Int { note(9); return 9 }
}
/// Passed only where no caller knows the type.
struct Drum: Speaker {
    var skin = seed &+ 10
    @inline(never) func speak() -> Int { note(10); return skin }
    @inline(never) static func volume() -> Int { note(11); return 11 }
}

class Beast {
    var legs = seed
    @inline(never) func cry() -> Int { note(20); return legs }
    @inline(never) func rest() -> Int { note(21); return legs &+ 1 }
    @inline(never) class func rank() -> Int { note(22); return 22 }
    /// `self` is handed to a function that takes a class object.
    @inline(never) func introduce() -> Int { hush(self) &+ quiet(self) &+ 1 }
}
class Lynx: Beast {
    @inline(never) override func cry() -> Int { note(23); return legs &+ 2 }
    @inline(never) override class func rank() -> Int { note(24); return 24 }
}
class Stoat: Beast {
    @inline(never) override func cry() -> Int { note(25); return legs &+ 3 }
    @inline(never) override func rest() -> Int { note(26); return 26 }
}
final class Vole: Beast {
    @inline(never) override func cry() -> Int { note(27); return 27 }
    @inline(never) override class func rank() -> Int { note(28); return 28 }
}

nonisolated(unsafe) var penned: Beast = Lynx()
nonisolated(unsafe) var voices: [any Speaker] = [Reed(), Horn(), Drum()]

// MARK: - Generic arguments: tables that the callers pass

/// One conformance, from three callers with a struct, a class and an enum.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func hear<T: Speaker>(_ x: T) -> Int { x.speak() &+ T.volume() }

/// Two conformances, of a struct and of a class.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func gauge<T: Speaker & Weigher>(_ x: T) -> Int { x.speak() &+ x.weigh() }

/// One caller only, and so one table.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func solo<T: Weigher>(_ x: T) -> Int { x.weigh() }

@inline(never) func useGeneric() {
    note(hear(Reed()))
    note(hear(Horn()))
    note(hear(seed > 2 ? Bell.low : Bell.high(seed)))
    note(gauge(Reed()))
    note(gauge(Horn()))
    note(solo(Bell.high(seed)))
}

// MARK: - Value witnesses on the generic argument

nonisolated(unsafe) var kept: [Any] = []

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func twice<T>(_ x: T) -> (T, T) { (x, x) }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func overwrite<T>(_ target: inout T, _ value: T) { target = value }

@inline(never) func useValues() {
    let reeds = twice(Reed())
    let horns = twice(Horn())
    let bells = twice(Bell.high(seed))
    note(reeds.0.pitch &+ horns.1.pitch &+ bells.0.speak())
    var reed = Reed()
    overwrite(&reed, Reed())
    var bell = Bell.low
    overwrite(&bell, Bell.high(seed))
    note(reed.pitch &+ bell.weigh())
}

// MARK: - Class objects

/// Fresh objects of one class.
@inline(never) func pet(_ beast: Beast) -> Int { beast.cry() }
/// Fresh objects of several classes.
@inline(never) func herd(_ beast: Beast) -> Int { beast.cry() &+ beast.rest() }
/// `self` of a method of the root class.
@inline(never) func hush(_ beast: Beast) -> Int { beast.rest() }
/// `self` of a method of the root class, and no other caller.
@inline(never) func quiet(_ beast: Beast) -> Int { beast.cry() &+ 2 }
/// An object from a global: no caller knows its class.
@inline(never) func fetch(_ beast: Beast) -> Int { beast.cry() &* 3 }
/// One caller passes a fresh object and one its own parameter.
@inline(never) func mixed(_ beast: Beast) -> Int { beast.rest() &* 5 }
@inline(never) func handMixed(_ beast: Beast) -> Int { mixed(beast) &+ 1 }
/// The caller leaves the second argument without a use.
@inline(never) func trim(_ beast: Beast, _ unused: Beast) -> Int { beast.cry() &+ 7 }

@inline(never) func useObjects() {
    note(pet(Lynx()))
    note(pet(Lynx()))
    note(herd(Stoat()))
    note(herd(Vole()))
    note(herd(seed > 3 ? Lynx() : Beast()))
    note(Stoat().introduce())
    note(Vole().introduce())
    note(fetch(penned))
    note(mixed(Vole()))
    note(handMixed(penned))
    note(trim(Stoat(), Vole()))
    note(trim(Lynx(), penned))
}

// MARK: - Metatypes

@inline(never) func ranked(_ kind: Beast.Type) -> Int { kind.rank() }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func loudness<T: Speaker>(_ kind: T.Type) -> Int { T.volume() }

@inline(never) func useMetatypes() {
    note(ranked(Lynx.self))
    note(ranked(Vole.self))
    note(loudness(Reed.self))
    note(loudness(Bell.self))
}

// MARK: - Handing on and recursion

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func inner<T: Speaker>(_ x: T) -> Int { x.speak() &* 2 }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func relay<T: Speaker>(_ x: T) -> Int { inner(x) &+ 1 }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func dive<T: Speaker>(_ x: T, _ depth: Int) -> Int {
    if depth <= 0 { return x.speak() }
    return dive(x, depth &- 1) &+ x.speak()
}

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func ping<T: Weigher>(_ x: T, _ depth: Int) -> Int {
    if depth <= 0 { return x.weigh() }
    return pong(x, depth &- 1) &+ x.weigh()
}
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func pong<T: Weigher>(_ x: T, _ depth: Int) -> Int {
    if depth <= 1 { return x.weigh() &* 2 }
    return ping(x, depth &- 2) &* x.weigh()
}

@inline(never) func prowl(_ beast: Beast, _ depth: Int) -> Int {
    if depth <= 0 { return beast.cry() }
    return prowl(beast, depth &- 1) &+ beast.rest()
}

@inline(never) func useHanding() {
    note(relay(Reed()))
    note(relay(Horn()))
    note(dive(Horn(), seed))
    note(dive(Bell.low, seed))
    note(ping(Reed(), seed))
    note(ping(Bell.high(seed), seed))
    note(prowl(Stoat(), seed))
}

// MARK: - Value witnesses of types whose tables are not all in the image

/// A struct whose fields need a witness to copy, so that it has a value witness table of its own.
struct Parcel { var box: AnyObject; var count: Int }
final class Kite { var span = seed }

/// Called with `Parcel` and with a class instance: the table of the second is the runtime's, outside the image.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func pair<T>(_ x: T) -> (Int, T, T) { (7, x, x) }

/// Called with a type of this image and types of the standard library.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func doubled<T>(_ x: T) -> (T, T, Int) { (x, x, 2) }

extension Int: Weigher {
    @inline(never) func weigh() -> Int { note(12); return self }
}

/// A conformance of a type of this image and one of a type of the standard library.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func scale<T: Weigher>(_ x: T) -> Int { x.weigh() &+ 100 }

struct Crate0 { var box: AnyObject }
struct Crate1 { var box: AnyObject; var a: Int }
struct Crate2 { var box: AnyObject; var a, b: Int }
struct Crate3 { var a: Int; var box: AnyObject }
struct Crate4 { var box, other: AnyObject }
struct Crate5 { var box: AnyObject; var text: String }
struct Crate6 { var text: String; var a: Int }
struct Crate7 { var box: AnyObject?; var a: UInt8 }
struct Crate8 { var list: [Int]; var box: AnyObject }
struct Crate9 { var box, other, third: AnyObject }

/// Called with structs of ten types.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func many<T>(_ x: T) -> (T, T, T) { (x, x, x) }

@inline(never) func useWitnesses() {
    let parcels = pair(Parcel(box: Kite(), count: seed))
    let kites = pair(Kite())
    note(parcels.1.count &+ kites.2.span)
    note(doubled(Parcel(box: Kite(), count: 1)).0.count)
    note(doubled(seed).1)
    note(doubled("\(seed)").0.utf8.count)
    note(scale(Reed()))
    note(scale(seed))
}

@inline(never) func useCrates() {
    let box: AnyObject = Kite()
    note(many(Crate0(box: box)).0.box === box ? 1 : 0)
    note(many(Crate1(box: box, a: 1)).0.a)
    note(many(Crate2(box: box, a: 2, b: 2)).0.b)
    note(many(Crate3(a: 3, box: box)).0.a)
    note(many(Crate4(box: box, other: box)).0.box === box ? 4 : 0)
    note(many(Crate5(box: box, text: "five")).0.text.utf8.count)
    note(many(Crate6(text: "six", a: 6)).0.a)
    note(many(Crate7(box: box, a: 7)).0.box == nil ? 0 : 7)
    note(many(Crate8(list: [8], box: box)).0.list.count)
    note(many(Crate9(box: box, other: box, third: box)).0.box === box ? 9 : 0)
}

// MARK: - Entered also in other ways

/// Called directly, and also through a closure: its callers are not all of its ways in.
@inline(never) func both(_ beast: Beast) -> Int { beast.cry() &+ 11 }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func shared<T: Speaker>(_ x: T) -> Int { x.speak() &+ 12 }

/// Stored in a table, so its own argument is not known; it calls `sink`.
@inline(never) func stored(_ beast: Beast) -> Int { sink(beast) &+ 13 }
@inline(never) func sink(_ beast: Beast) -> Int { beast.rest() &+ 14 }
nonisolated(unsafe) var handlers: [(Beast) -> Int] = [stored, stored]

/// A global function value: the address of `both` itself is stored there.
nonisolated(unsafe) var action: (Beast) -> Int = stored

struct Cage {
    var beast: Beast
    var size: Int { @inline(never) get { beast.legs } }
}
@inline(never) func measure(_ cage: Cage) -> Int { cage.beast.cry() &+ cage.size }

@inline(never) func useOthers() {
    note(both(Lynx()))
    var closure: (Beast) -> Int = { both($0) }
    if seed > 1 { closure = { hush($0) } }
    note(closure(Stoat()))
    note(shared(Reed()))
    let speaking: (Horn) -> Int = shared
    note(speaking(Horn()))
    handlers[seed % 2] = both
    if seed > 4 { action = both }
    note(action(Stoat()))
    note(handlers[seed & 1](Lynx()))
    let path: KeyPath<Cage, Int> = \Cage.size
    note(Cage(beast: Vole())[keyPath: path])
    note(measure(Cage(beast: Vole())))
}

// MARK: - Existentials opened and handed on

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func opened<T: Speaker>(_ x: T) -> Int { x.speak() &+ 15 }

/// Never called with a known type: its only caller opens an existential from a global.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func stranger<T: Speaker>(_ x: T) -> Int { x.speak() &+ T.volume() &+ 16 }

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func talk(_ x: any Speaker) -> Int { opened(x) }

@inline(never) func unnamed(_ x: any Speaker) -> Int { stranger(x) }

@inline(never) func useExistentials() {
    note(talk(Reed()))
    note(talk(Horn()))
    note(unnamed(voices[seed % 3]))
}

// MARK: - Async and throwing

struct Spill: Error {}

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func pour<T: Weigher>(_ x: T) throws -> Int {
    let amount = x.weigh()
    if amount > 100 { throw Spill() }
    return amount
}

@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func later<T: Speaker>(_ x: T) async -> Int {
    await Task.yield()
    return x.speak()
}

@inline(never) func wake(_ beast: Beast) async -> Int {
    await Task.yield()
    return beast.cry()
}

@inline(never) func useEffects() async {
    note((try? pour(Reed())) ?? 0)
    note((try? pour(Horn())) ?? 0)
    note(await later(Reed()))
    note(await later(Bell.low))
    note(await wake(Lynx()))
    note(await wake(Stoat()))
}

// MARK: - Merged functions

@inline(never) func twinLeft(_ beast: Beast) -> Int {
    note(31)
    return beast.cry() &+ beast.rest() &+ 31
}
@inline(never) func twinRight(_ beast: Beast) -> Int {
    note(31)
    return beast.cry() &+ beast.rest() &+ 31
}

@inline(never) func useTwins() {
    note(twinLeft(Lynx()))
    note(twinRight(Stoat()))
}

// MARK: - A switch over all cases beside calls through tables

enum Gear { case one, two, three, four, five, six, seven, eight, nine, ten }

/// No range check in front of the table: the switch is over all cases.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func shift<T: Speaker>(_ gear: Gear, _ x: T, _ beast: Beast) -> Int {
    let base = x.speak() &+ beast.cry()
    switch gear {
    case .one: note(41)
    case .two: note(42); note(1)
    case .three: note(base)
    case .four: total &-= 44
    case .five: note(45); total &*= 3
    case .six: note(beast.rest())
    case .seven: total ^= 47
    case .eight: note(x.speak() &+ 48)
    case .nine: note(49); note(base); note(2)
    case .ten: total &+= base &* 50
    }
    return base &+ beast.rest()
}

@inline(never) func pickGear(_ n: Int) -> Gear {
    let all: [Gear] = [.one, .two, .three, .four, .five, .six, .seven, .eight, .nine, .ten]
    return all[n % 10]
}

@inline(never) func useGears() {
    note(shift(pickGear(seed), Reed(), Lynx()))
    note(shift(pickGear(seed &+ 3), Horn(), Stoat()))
}

@main struct Callers {
    static func main() async {
        useGeneric()
        useValues()
        useWitnesses()
        useCrates()
        useObjects()
        useMetatypes()
        useHanding()
        useOthers()
        useExistentials()
        await useEffects()
        useTwins()
        useGears()
    }
}
