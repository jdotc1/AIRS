// Static arrays and static objects: array literals of constants of every element type whose size is
// fixed by its name, of others, and the instances that the compiler lays out itself.

public struct Pair: Sendable { public var a: Int; public var b: UInt8 }          // size 9, stride 16
public struct Triple: Sendable { public var a: UInt8; public var b: UInt8; public var c: UInt8 }
public struct Named: Sendable { public var name: StaticString; public var f: @convention(c) @Sendable (Int) -> Int }
public enum Choice: Sendable { case a, b, c(Int) }
public final class Box: Sendable { public let x: Int; public let y: Int; public init(_ x: Int, _ y: Int) { self.x = x; self.y = y } }
public final class Wrapper<T: Sendable>: Sendable { public let v: T; public init(_ v: T) { self.v = v } }
public func inc(_ x: Int) -> Int { x &+ 1 }
public func dec(_ x: Int) -> Int { x &- 1 }

@inline(never) public func sink<T>(_ t: T) { print(t) }

public let gInts: [Int] = [1, 2, 3, 4, 5]
public let gBytes: [UInt8] = [1, 2, 3]
public let gStrings: [String] = ["alpha", "a much longer string that is not small at all", "c"]
public let gNested: [[Int]] = [[10, 11], [12, 13, 14]]
public let gSimd: [SIMD4<Float>] = [SIMD4(1, 2, 3, 4), SIMD4(5, 6, 7, 8)]
public let gPairs: [Pair] = [Pair(a: 1, b: 2), Pair(a: 3, b: 4)]
public let gEmpty: [Int] = []
public let gDict: [String: Int] = ["one": 1, "two": 2]
public let gSet: Set<Int> = [1, 2, 3]
public let gBox = Box(7, 8)
public let gWrapper = Wrapper<Int>(9)
public let gBoxes: [Box] = [Box(21, 22), Box(23, 24)]
public nonisolated(unsafe) var gVarInts: [Int] = [100, 200]

public func fInts() -> [Int] { [11, 22, 33] }
public func fUInts() -> [UInt] { [34, 35, 36, 37] }
public func fInt64s() -> [Int64] { [38, 39, 40] }
public func fUInt64s() -> [UInt64] { [41, 42] }
public func fInt32s() -> [Int32] { [43, 44, 45] }
public func fUInt32s() -> [UInt32] { [46, 47, 48, 49, 50] }
public func fInt16s() -> [Int16] { [51, -52, 53] }
public func fUInt16s() -> [UInt16] { [54, 55, 56, 57] }
public func fInt8s() -> [Int8] { [58, -59, 60] }
public func fBytes() -> [UInt8] { [61, 62, 63, 64, 65] }
public func fBools() -> [Bool] { [true, false, true, true] }
public func fDoubles() -> [Double] { [1.5, 2.5] }
public func fFloats() -> [Float] { [3.5, 4.5, 5.5] }
public func fTriples() -> [Triple] { [Triple(a: 1, b: 2, c: 3), Triple(a: 4, b: 5, c: 6)] }
public func fPairs() -> [Pair] { [Pair(a: 5, b: 6), Pair(a: 7, b: 8), Pair(a: 9, b: 1)] }
public func fStrings() -> [String] { ["x", "yy", "a long string literal beyond fifteen bytes"] }
public func fStatic() -> [StaticString] { ["q", "rr", "a static string of more than fifteen bytes"] }
public func fNamed() -> [Named] { [Named(name: "inc", f: inc), Named(name: "dec", f: dec)] }
public func fFuncs() -> [@convention(c) (Int) -> Int] { [inc, dec] }
public func fClosures() -> [(Int) -> Int] { [inc, dec] }
public func fVoids() -> [Void] { [(), (), ()] }
public func fChoices() -> [Choice] { [.a, .c(66), .b] }
public func fOptionals() -> [Int?] { [67, nil, 68] }
public func fTuples() -> [(String, Int)] { [("k", 69), ("l", 70)] }
public func fMetatypes() -> [Any.Type] { [Int.self, String.self] }
public func fAny() -> [Any] { [71, "two"] }
public func fSimd8() -> [SIMD8<Double>] { [SIMD8(repeating: 2)] }
// Elements aligned to 16 bytes, which moves the object further from its once token.
@available(macOS 15.0, *) public func fInt128s() -> [Int128] { [91, 92, 93] }
public func fContiguous() -> ContiguousArray<Int> { [72, 72, 72, 72] }
public func fSum() -> Int { var s = 0; for x in [73, 1, 4, 1, 5, 9, 2, 6] { s &+= x }; return s }
public func fDictionary() -> [Int: String] { [1: "a", 2: "b"] }
public func fSet() -> Set<String> { ["u", "v", "w"] }
public func fSwitch(_ s: String) -> Int {
  switch s {
  case "a0": return 0; case "a1": return 1; case "a2": return 2; case "a3": return 3; case "a4": return 4; case "a5": return 5
  case "a6": return 6; case "a7": return 7; case "a8": return 8; case "a9": return 9; case "b0": return 10; case "b1": return 11
  case "b2": return 12; case "b3": return 13; case "b4": return 14; case "b5": return 15; case "b6": return 16; case "b7": return 17
  default: return -1 }
}
public struct Holder { public static let table: [UInt32] = [0xdead, 0xbeef]; public static let instance = Box(81, 82) }

public func useAll(_ s: String) {
  sink(gInts); sink(gBytes); sink(gStrings); sink(gNested); sink(gSimd); sink(gPairs); sink(gEmpty); sink(gDict); sink(gSet)
  sink(gBox); sink(gWrapper); sink(gBoxes); gVarInts.append(1); sink(gVarInts); sink(Holder.table); sink(Holder.instance)
  sink(fInts()); sink(fUInts()); sink(fInt64s()); sink(fUInt64s()); sink(fInt32s()); sink(fUInt32s()); sink(fInt16s())
  sink(fUInt16s()); sink(fInt8s()); sink(fBytes()); sink(fBools()); sink(fDoubles()); sink(fFloats()); sink(fTriples())
  sink(fPairs()); sink(fStrings()); sink(fStatic()); sink(fNamed()); sink(fFuncs()); sink(fClosures()); sink(fVoids())
  sink(fChoices()); sink(fOptionals()); sink(fTuples()); sink(fMetatypes()); sink(fAny()); sink(fSimd8())
  sink(fContiguous()); sink(fSum()); sink(fDictionary()); sink(fSet()); sink(fSwitch(s))
  if #available(macOS 15.0, *) { sink(fInt128s()) }
}
