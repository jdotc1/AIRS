// Owned source for switches that become tables of jumps, and for the async functions whose pointers
// code passes around. It is compiled and read as data, never run.

public nonisolated(unsafe) var tally: [Int] = []

@inline(never) public func red(_ value: Int) { tally.append(value) }
@inline(never) public func green(_ value: Int) { tally.append(value &* 3) }
@inline(never) public func blue(_ value: Int) { tally.append(value &- 7) }
@inline(never) public func gray(_ first: Int, _ second: Int) { tally.append(first ^ second) }

/// Sixteen cases and a default, from 0. With -O the backend makes no table for only a few.
@inline(never) public func pickInt(_ choice: Int) {
    switch choice {
    case 0: red(10)
    case 1: green(11); red(1)
    case 2: blue(12)
    case 3: gray(13, 2)
    case 4: red(14); blue(2)
    case 5: green(15)
    case 6: blue(16); green(3); red(4)
    case 7: gray(17, 5); red(6)
    case 8: red(200)
    case 9: gray(201, 2)
    case 10: blue(202); green(3); red(4)
    case 11: green(203); red(1)
    case 12: red(204); blue(2)
    case 13: gray(205, 5); red(6)
    case 14: blue(206)
    case 15: green(207)
    default: blue(99)
    }
}

/// A lower bound other than 0.
@inline(never) public func pickByte(_ choice: UInt8) {
    switch choice {
    case 40: red(20)
    case 41: green(21); red(1)
    case 42: blue(22)
    case 43: gray(23, 2)
    case 44: red(24); blue(2)
    case 45: green(25)
    case 46: blue(26); green(3); red(4)
    case 47: gray(27, 5); red(6)
    case 48: green(28); blue(8)
    case 49: red(300)
    case 50: gray(301, 2)
    case 51: blue(302); green(3); red(4)
    case 52: green(303); red(1)
    case 53: red(304); blue(2)
    case 54: gray(305, 5); red(6)
    case 55: blue(306)
    default: red(98)
    }
}

/// Far more than 256 words of code, so that an entry needs more than one byte.
@inline(never) public func pickLong(_ choice: Int) {
    switch choice {
    case 0:
        red(100); green(101); blue(102); gray(103, 1); red(104); blue(105); green(106); red(107); gray(108, 2); blue(109)
        green(110); red(111); blue(112); gray(113, 3); green(114); red(115); blue(116); green(117); red(118); gray(119, 4)
        red(120); red(121); blue(122); green(123); gray(124, 5); blue(125); red(126); green(127); blue(128); red(129)
    case 1:
        green(200); blue(201); red(202); gray(203, 1); green(204); red(205); blue(206); green(207); gray(208, 2); red(209)
        blue(210); green(211); red(212); gray(213, 3); blue(214); green(215); red(216); blue(217); green(218); gray(219, 4)
        green(220); green(221); red(222); blue(223); gray(224, 5); red(225); green(226); blue(227); red(228); green(229)
    case 2:
        blue(300); red(301); green(302); gray(303, 1); blue(304); green(305); red(306); blue(307); gray(308, 2); green(309)
        red(310); blue(311); green(312); gray(313, 3); red(314); blue(315); green(316); red(317); blue(318); gray(319, 4)
        blue(320); blue(321); green(322); red(323); gray(324, 5); green(325); blue(326); red(327); green(328); blue(329)
    case 3:
        red(400); blue(401); green(402); gray(403, 1); red(404); green(405); blue(406); red(407); gray(408, 2); green(409)
        blue(410); red(411); green(412); gray(413, 3); red(414); blue(415); red(416); green(417); blue(418); gray(419, 4)
        red(420); blue(421); red(422); green(423); gray(424, 5); blue(425); green(426); red(427); blue(428); green(429)
    case 4: red(5)
    case 5: green(6)
    case 6: blue(7)
    case 7: gray(8, 9)
    case 8: red(9); green(9)
    case 9: red(400)
    case 10: gray(401, 2)
    case 11: blue(402); green(3); red(4)
    case 12: green(403); red(1)
    case 13: red(404); blue(2)
    case 14: gray(405, 5); red(6)
    case 15: blue(406)
    default: blue(1)
    }
}

public enum Direction: Int, Sendable {
    case north, northEast, east, southEast, south, southWest, west, northWest, up, down
}

/// All cases and no default: nothing to check.
@inline(never) public func steer(_ direction: Direction) {
    switch direction {
    case .north: red(30)
    case .northEast: green(31); red(1)
    case .east: blue(32)
    case .southEast: gray(33, 2)
    case .south: red(34); blue(2)
    case .southWest: green(35)
    case .west: blue(36); green(3); red(4)
    case .northWest: gray(37, 5); red(6)
    case .up: green(38); blue(8)
    case .down: blue(39); blue(9)
    }
}

/// The user's own guard stands before a switch over an enumeration made from a raw value.
@inline(never) public func steerRaw(_ raw: Int, _ limit: Int) {
    guard raw < limit, let direction = Direction(rawValue: raw) else { return red(-1) }
    switch direction {
    case .north: blue(50)
    case .northEast: gray(51, 1); green(2)
    case .east: red(52)
    case .southEast: green(53); blue(3)
    case .south: gray(54, 4)
    case .southWest: red(55); red(5)
    case .west: green(56)
    case .northWest: blue(57); gray(6, 7)
    case .up: red(58); green(8)
    case .down: green(59); green(9)
    }
    blue(raw)
}

/// The user's own guard allows more values than the switch behind it has cases: a caller of
/// `unsafeBitCast` promises that no other value arrives. The table ends before the guard's bound.
@inline(never) public func steerWide(_ raw: UInt) {
    guard raw <= 20 else { return red(-2) }
    switch unsafeBitCast(UInt8(truncatingIfNeeded: raw), to: Direction.self) {
    case .north: red(130)
    case .northEast: green(131); red(1)
    case .east: blue(132)
    case .southEast: gray(133, 2)
    case .south: red(134); blue(2)
    case .southWest: green(135)
    case .west: blue(136); green(3); red(4)
    case .northWest: gray(137, 5); red(6)
    case .up: green(138); blue(8)
    case .down: blue(139); blue(9)
    }
}

@inline(never) public func halved(_ raw: UInt) -> UInt { tally.append(Int(bitPattern: raw)); return raw >> 1 }

/// The same, with the value changed by a call between the guard and the switch.
@inline(never) public func steerChanged(_ raw: UInt) {
    guard raw <= 20 else { return red(-3) }
    let next = halved(raw)
    switch unsafeBitCast(UInt8(truncatingIfNeeded: next), to: Direction.self) {
    case .north: blue(140)
    case .northEast: gray(141, 1); green(2)
    case .east: red(142)
    case .southEast: green(143); blue(3)
    case .south: gray(144, 4)
    case .southWest: red(145); red(5)
    case .west: green(146)
    case .northWest: blue(147); gray(6, 7)
    case .up: red(148); green(8)
    case .down: green(149); green(9)
    }
}

/// Two switches, so two tables, in one function.
@inline(never) public func twice(_ first: Int, _ second: Int) {
    switch first {
    case 0: red(60)
    case 1: green(61); red(1)
    case 2: blue(62)
    case 3: gray(63, 2)
    case 4: red(64); blue(2)
    case 5: green(65)
    case 6: blue(66); green(3)
    case 7: gray(67, 5)
    case 8: red(500)
    case 9: gray(501, 2)
    case 10: blue(502); green(3); red(4)
    case 11: green(503); red(1)
    case 12: red(504); blue(2)
    case 13: gray(505, 5); red(6)
    case 14: blue(506)
    case 15: green(507)
    default: blue(97)
    }
    switch second {
    case 10: gray(70, 1)
    case 11: blue(71); green(1)
    case 12: red(72)
    case 13: green(73); blue(4)
    case 14: blue(74)
    case 15: red(75); red(5)
    case 16: green(76)
    case 17: gray(77, 3); blue(6)
    case 18: red(78); green(7)
    case 19: red(600)
    case 20: gray(601, 2)
    case 21: blue(602); green(3); red(4)
    case 22: green(603); red(1)
    case 23: red(604); blue(2)
    case 24: gray(605, 5); red(6)
    case 25: blue(606)
    default: red(96)
    }
}

/// A switch inside a loop.
@inline(never) public func walk(_ steps: [UInt8]) {
    for step in steps {
        switch step {
        case 0: red(80)
        case 1: green(81); red(1)
        case 2: blue(82)
        case 3: gray(83, 2)
        case 4: red(84); blue(2)
        case 5: green(85)
        case 6: blue(86); green(3)
        case 7: gray(87, 5)
        case 8: red(88); gray(8, 8)
        case 9: red(700)
        case 10: gray(701, 2)
        case 11: blue(702); green(3); red(4)
        case 12: green(703); red(1)
        case 13: red(704); blue(2)
        case 14: gray(705, 5); red(6)
        case 15: blue(706)
        default: blue(95)
        }
    }
}

#if !NO_ASYNC
public protocol Worker: Sendable {
    func work(_ value: Int) async -> Int
}

public struct Adder: Worker {
    public let step: Int
    public init(step: Int) { self.step = step }
    @inline(never) public func work(_ value: Int) async -> Int { await leaf(value &+ step) }
}

public class Machine: @unchecked Sendable {
    private final var total = 0
    public init() {}
    @inline(never) public func turn(_ value: Int) async -> Int {
        total &+= await leaf(value)
        return total
    }
}

/// Coroutine accessors, whose records are not those of async functions.
struct Cell {
    var stored: [Int] = []
    var lent: [Int] {
        @inline(never) yielding borrow { red(1); yield stored; green(2) }
        @inline(never) yielding mutate { blue(3); yield &stored; red(4) }
    }
}

@inline(never) public func borrowCell(_ value: Int) -> Int {
    var cell = Cell()
    cell.lent.append(value)
    return cell.lent.count
}

@inline(never) public func leaf(_ value: Int) async -> Int {
    await Task.yield()
    return value &+ 1
}

@inline(never) public func direct(_ value: Int) async -> Int {
    let first = await leaf(value)
    return await leaf(first) &* 2
}

@inline(never) public func together(_ value: Int) async -> Int {
    async let left = leaf(value)
    async let right = direct(value &+ 1)
    return await left &+ right
}

@inline(never) public func start(_ value: Int) -> Task<Int, Never> {
    Task { await leaf(value &* 3) }
}

@inline(never) public func startDetached(_ value: Int) -> Task<Int, Never> {
    Task.detached { await direct(value &- 4) }
}

@inline(never) public func gather(_ values: [Int]) async -> Int {
    await withTaskGroup(of: Int.self) { group in
        for value in values {
            group.addTask { await leaf(value) }
        }
        var sum = 0
        for await part in group { sum &+= part }
        return sum
    }
}

@inline(never) public func apply(_ body: @Sendable (Int) async -> Int, _ value: Int) async -> Int {
    await body(value)
}

@inline(never) public func passClosure(_ value: Int, _ extra: Int) async -> Int {
    let plain = await apply({ await leaf($0) }, value)
    return await apply({ await leaf($0 &+ extra) }, plain)
}

public struct Refusal: Error { public let value: Int }

@inline(never) public func refuse(_ value: Int) async throws -> Int {
    let next = await leaf(value)
    if next > 10 { throw Refusal(value: next) }
    return next
}

@inline(never) public func ask(_ worker: any Worker, _ machine: Machine, _ value: Int) async -> Int {
    let first = await worker.work(value)
    let second = await machine.turn(first)
    return (try? await refuse(second)) ?? second
}
#endif
