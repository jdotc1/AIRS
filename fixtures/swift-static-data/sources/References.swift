// Ways in which code reaches Objective-C selectors, classes and protocols. Owned, invented names; compiled and
// inspected, never run.
import Foundation

@objc public protocol LanternKeeping: NSObjectProtocol {
    func trimTheWick()
    @objc optional func polishTheBrass()
}
@objc public protocol OrchardTending { func gatherTheQuinces(_ count: Int) -> Int }

public class CopperKettle: NSObject {
    @objc public var spoutLength: Int = 3
    @objc public dynamic var whistlePitch: Int = 440
    @objc public dynamic func startToWhistle() {}
    @objc public dynamic func pourInto(_ cup: NSObject, slowly: Bool) -> Int { slowly ? 1 : 2 }
    @objc public class func forgeAnother() -> CopperKettle { CopperKettle() }
    public override var description: String { "kettle of " + super.description }
    public override init() { super.init() }
    public override func isEqual(_ object: Any?) -> Bool { super.isEqual(object) }
    public override class func description() -> String { "class of " + super.description() }
    public override class func resolveInstanceMethod(_ selector: Selector!) -> Bool { super.resolveInstanceMethod(selector) }
}

public final class SilverLantern: NSObject, LanternKeeping, OrchardTending {
    public func trimTheWick() {}
    public func polishTheBrass() {}
    public func gatherTheQuinces(_ count: Int) -> Int { count }
}

// MARK: - Selectors

public func chosenSelector() -> Selector { #selector(CopperKettle.startToWhistle) }
public func sameSelectorAgain() -> Selector { #selector(CopperKettle.startToWhistle) }
public func twoSelectors(_ flag: Bool) -> Selector {
    flag ? #selector(CopperKettle.pourInto(_:slowly:)) : #selector(getter: CopperKettle.spoutLength)
}
@inline(never) public func use(_ value: Any?) { print(value as Any) }
public func plainCalls(_ kettle: CopperKettle) -> Int {
    kettle.startToWhistle()
    kettle.whistlePitch += 1
    return kettle.pourInto(kettle, slowly: true) + kettle.whistlePitch
}
public func sameCallAgain(_ kettle: CopperKettle) { kettle.startToWhistle() }
public func foundationCalls(_ text: NSString, _ list: NSMutableArray) -> Int {
    list.add(text.uppercased)
    list.removeLastObject()
    return text.length + list.count
}
public func optionalCalls(_ keeper: any LanternKeeping) {
    keeper.trimTheWick()
    keeper.polishTheBrass?()
}
public func responds(_ object: NSObject) -> Bool {
    object.responds(to: #selector(CopperKettle.startToWhistle)) || object.responds(to: Selector(("waterTheGeraniums")))
}
public func performs(_ object: NSObject) { _ = object.perform(#selector(CopperKettle.startToWhistle)) }
public let keptSelector: Selector = #selector(CopperKettle.startToWhistle)
public let keptSelectors: [Selector] = [#selector(CopperKettle.startToWhistle), #selector(getter: CopperKettle.whistlePitch)]
public func pointerToSelector() {
    var selector = #selector(CopperKettle.startToWhistle)
    withUnsafePointer(to: &selector) { use($0) }
}

// MARK: - Classes

public func metatypes() { use(NSString.self); use(NSDateFormatter.self); use(NSProcessInfo.self) }
public func classObjects() -> [AnyClass] { [NSMutableArray.self, NSNumber.self, CopperKettle.self] }
public func creations() { use(NSMutableDictionary()); use(DateFormatter()); use(NSCountedSet()) }
public func ownCreations() { use(CopperKettle()); use(SilverLantern()); use(CopperKettle.forgeAnother()) }
public func casts(_ object: Any) {
    use(object as? NSNumber)
    use(object as? NSOrderedSet)
    use(object is NSDecimalNumber)
    use(object as? CopperKettle)
}
public func forcedCast(_ object: AnyObject) -> NSIndexSet { object as! NSIndexSet }
public func classCalls() -> String { NSString.path(withComponents: ["pantry", "shelf"]) + NSStringFromSelector(Selector(("oilTheHinges"))) }
public func named() -> AnyClass? { NSClassFromString("NSURLCache") }
public func ownName() -> String { NSStringFromClass(CopperKettle.self) }
public typealias NSDateFormatter = DateFormatter
public typealias NSProcessInfo = ProcessInfo

// MARK: - Protocols

public func conforming(_ object: AnyObject) -> (any LanternKeeping)? { object as? any LanternKeeping }
public func checking(_ object: AnyObject) -> Bool { object is any OrchardTending }
public func conformsCheck(_ object: NSObject) -> Bool {
    object.conforms(to: LanternKeeping.self as Protocol) && object.conforms(to: NSCopying.self as Protocol)
}
public func protocolValues() -> [Protocol] { [LanternKeeping.self, OrchardTending.self, NSCoding.self] }
public func oneProtocol() -> Protocol { NSSecureCoding.self }
