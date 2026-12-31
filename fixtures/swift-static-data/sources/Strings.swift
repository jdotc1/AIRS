// Large string literals in every form we know. Owned, invented words; compiled and inspected, never run.
import Foundation

// MARK: - Sinks

@inline(never) public func swallow(_ text: String) { print(text) }
@inline(never) public func swallowStatic(_ text: StaticString) { print(text) }
@inline(never) public func swallowPair(_ first: String, _ second: String) { print(first, second) }

// MARK: - Returned, passed, chosen, interpolated

@inline(never) public func returned() -> String { "a returned sentence about copper kettles" }
public func passed() { swallow("a passed sentence about velvet umbrellas") }
public func chosen(_ flag: Bool) -> String { flag ? "the first choice is a walnut cabinet" : "the other choice is a marble staircase" }
public func chosenPassed(_ flag: Bool) { swallow(flag ? "choose the lighthouse with green shutters" : "choose the windmill with yellow sails") }
public func chosenMixed(_ flag: Bool) -> String { flag ? "a long branch beside a short one here" : "tiny" }
public func chosenThree(_ n: Int) -> String {
    n == 0 ? "zeroth option: a basket of plums" : n == 1 ? "first option: a crate of quinces" : "last option: a sack of chestnuts"
}
public func interpolated(_ n: Int) -> String { "the gardener planted exactly \(n) rows of purple tulips today" }

// MARK: - StaticString, preconditions, fatal errors

public func staticText() { swallowStatic("a static sentence about pewter spoons") }
public func staticReturned() -> StaticString { "a returned static sentence of brass" }
public func staticChosen(_ flag: Bool) -> StaticString { flag ? "static choice of the northern orchard" : "static choice of the southern meadow" }
public func guarded(_ n: Int) { precondition(n > 0, "the number of paper boats must be positive") }
public func asserted(_ n: Int) { assert(n > 0, "the number of clay pots must be positive") }
public func doomed() -> Never { fatalError("the clockwork sparrow has stopped singing") }
public func unreachableCase(_ n: Int) { if n < 0 { preconditionFailure("negative amounts of porridge are impossible") } }

// MARK: - Constant data

public let constantWords = ["first static entry about maple syrup", "second static entry about birch bark", "third"]
public let constantTable: [String: String] = ["a dictionary key about river stones": "a dictionary value about mountain moss"]
public struct Parcel: Sendable { public let label: String; public let note: String; public let size: Int }
public let constantParcel = Parcel(label: "parcel label for the cinnamon jar", note: "parcel note: handle with woollen mittens", size: 3)
public let constantParcels = [Parcel(label: "parcel label for the ginger root", note: "brief", size: 1)]
public let globalGreeting = "a global greeting from the tin observatory"
nonisolated(unsafe) public var globalMutable = "a global variable about the velvet tortoise"
public let lazyWords: [String] = makeWords()
@inline(never) func makeWords() -> [String] { ["lazily made phrase about acorn flour", ProcessInfo.processInfo.processName] }
public let staticStringGlobal: StaticString = "a global static string of juniper"
public func readGlobals() { swallow(globalGreeting); swallow(globalMutable); swallow(lazyWords[0]); swallow(constantWords[1]); swallow(constantTable.keys.first!); swallow(constantParcel.note); swallow(constantParcels[0].label); swallowStatic(staticStringGlobal) }
public func localArray() -> [String] { ["local array element about saffron thread", "local array element about nutmeg shell"] }

// MARK: - Default arguments, enums, switches

public func defaulted(_ text: String = "a default argument about hazel branches") { swallow(text) }
public func useDefault() { defaulted() }
public enum Season: String, CaseIterable { case spring = "the season of pale blossoms", summer = "the season of heavy hay", short = "brr" }
public func season(_ text: String) -> Season? { Season(rawValue: text) }
public func seasonName(_ s: Season) -> String { s.rawValue }
public func switched(_ text: String) -> Int {
    switch text {
    case "match the porcelain elephant": return 1
    case "match the wooden rocking horse": return 2
    case "small": return 3
    default: return 0
    }
}

// MARK: - Source locations

public func theFunctionWithAQuiteLongInventedName() { swallow(#function); swallow(#file); swallow(#fileID) }

// MARK: - Not ASCII, zero bytes, tails, equal literals, lengths

public func notASCII() { swallow("café crème brûlée on the façade"); swallow("雨の日には古い灯台を訪ねる") }
public func emoji() -> String { "lanterns 🏮 and otters 🦦 together" }
public func emojiStatic() { swallowStatic("static lanterns 🏮 glowing softly") }
public func zeroInside() { swallow("before the zero byte\0after the zero byte") }
public func zeroInsideStatic() { swallowStatic("static before zero\0static after zero") }
public func zeroAtEnd() { swallow("a sentence that ends with a zero byte\0") }
public func tailWhole() { swallow("the silver kettle whistles quietly") }
public func tailPart() { swallow("kettle whistles quietly") }
// The part begins 16 bytes into the whole, where a linker that shares tails could still align it.
public func alignedTailWhole() { swallow("a little preludethen the rusty weathervane turns") }
public func alignedTailPart() { swallow("then the rusty weathervane turns") }
public func twiceOne() { swallow("an equal sentence about two herons") }
public func twiceTwo() -> String { "an equal sentence about two herons" }
public func equalStatic() { swallowStatic("an equal sentence about two herons") }
public func fifteen() { swallow("fifteen bytes!!") }
public func sixteen() { swallow("sixteen bytes!!!") }
public func seventeen() { swallow("seventeen bytes!!") }
public func small() { swallow("tea"); swallow(""); swallow("é"); swallowStatic("jam") }
public func huge() { swallow("amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles; amber lantern drifts over the quiet harbor while seven otters count pebbles;") }

// MARK: - Strings nearby that are no Swift literal objects

public final class MeadowlarkRegistryController: NSObject {
    @objc public var theRememberedPebbleCount: Int = 0
    @objc public func rememberTheSmoothestPebble() {}
}
public struct WanderingAlbatross { public var wingspanInCentimetres = 0 }
public func typeNames() { swallow(String(describing: WanderingAlbatross.self)); swallow(NSStringFromClass(MeadowlarkRegistryController.self)) }
public func keyPaths() -> (AnyKeyPath, String, Selector) {
    (\WanderingAlbatross.wingspanInCentimetres, #keyPath(MeadowlarkRegistryController.theRememberedPebbleCount),
     #selector(MeadowlarkRegistryController.rememberTheSmoothestPebble))
}
public func toC() { _ = puts("a sentence handed to the C library"); _ = strlen("another sentence measured by the C library") }
public func toCStatic() { let s: StaticString = "a static sentence handed to C"; s.withUTF8Buffer { _ = puts(UnsafeRawPointer($0.baseAddress!).assumingMemoryBound(to: CChar.self)) } }

// MARK: - An address minus 32 with the top bit set that is no literal

nonisolated(unsafe) public var anchoredCounters: (Int, Int, Int, Int, Int, Int) = (1, 2, 3, 4, 5, 6)
@inline(never) public func swallowWord(_ word: UInt) { print(word) }
public func taggedGlobal() {
    withUnsafeMutablePointer(to: &anchoredCounters) { swallowWord((UInt(bitPattern: $0) &- 32) | 0x8000_0000_0000_0000) }
}
public func taggedCText() {
    let s: StaticString = "text whose address we tag by hand"
    swallowWord((UInt(bitPattern: s.utf8Start) &- 32) | 0x8000_0000_0000_0000)
}
