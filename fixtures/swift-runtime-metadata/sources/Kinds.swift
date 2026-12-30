// Declarations of every nominal kind and most type spellings. Compiled only, never run.
import CoreGraphics
import Foundation

// MARK: - Structs and nesting

public struct Plain {
    public let width: Int
    public var height: Double
    var label: String
}

public struct Empty {}

public struct Marker: Hashable { var count: Int }

public struct Outer {
    public struct Middle {
        public struct Inner {
            public var depth: Int
        }
        public struct Marker { var flag: Bool }
        public var inner: Inner
        public var marker: Marker
    }
    public var middle: Middle
    var top: Kinds.Marker
}

private struct Hidden { var secret: Int }
fileprivate struct FileOnly { var code: Int }

public struct Keeper {
    private var hidden: Hidden
    fileprivate var file: FileOnly
}

public func localTypes() -> Any {
    struct Scratch { var first: Int; var second: String }
    enum Choice { case left, right(Scratch) }
    final class Cell {
        var scratch: Scratch?
        var choice: Choice = .left
    }
    return (Cell(), Choice.right(Scratch(first: 1, second: "x")))
}

// MARK: - Enums

public enum Direction { case north, south, east, west }
public enum Single { case value(Int) }
public enum Several {
    case pair(first: Int, second: String)
    case point(x: Double, y: Double)
    case plain(Plain)
    case bare
    case other
}
public enum Tree {
    case leaf
    indirect case node(Tree, value: Int, Tree)
}
public indirect enum Chain {
    case end
    case link(head: Int, tail: Chain)
}
public enum Uninhabited {}

// MARK: - Classes

public class Root {
    public var identifier: Int = 0
    public init() {}
    public func describe() -> String { "root" }
    public class func rank() -> Int { 0 }
    public func later() async throws -> Int { identifier }
}

public class Derived: Root {
    var extra: String = ""
    override public func describe() -> String { "derived" }
}

public class GenericBase<Item> {
    var item: Item?
    public init() {}
    public func current() -> Item? { item }
}

public class GenericDerived<Item, Other>: GenericBase<Item> {
    var other: Other?
}

public final class FixedDerived: GenericBase<Int> {
    var total: Int = 0
}

public final class Sealed {
    var value = 0
}

@propertyWrapper
public struct Clamped {
    private var stored: Int
    public var wrappedValue: Int {
        get { stored }
        set { stored = min(max(newValue, 0), 10) }
    }
    public init(wrappedValue: Int) { stored = min(max(wrappedValue, 0), 10) }
}

public final class References {
    weak var weakly: Root?
    unowned var strictly: Root
    unowned(unsafe) var unchecked: Root
    weak var weakObject: AnyObject?
    unowned var maybe: Root?
    weak var weakShape: (any ClassShape)?
    unowned var strictShape: any ClassShape
    lazy var computed: Int = 7
    @Clamped var level: Int = 3

    public init(root: Root, shape: any ClassShape) {
        strictly = root
        unchecked = root
        strictShape = shape
    }
}

public actor Ledger {
    var total = 0
    var history: [Int] = []
    func add(_ amount: Int) {
        total += amount
        history.append(amount)
    }
}

@globalActor
public actor Background {
    public static let shared = Background()
}

@Background
public final class Backlog {
    var pending: [Int] = []
}

// MARK: - Noncopyable types

public struct Resource: ~Copyable {
    var handle: Int32
    deinit {}
}

public enum Slot: ~Copyable {
    case vacant
    case filled(Resource)
}

public struct Cabinet: ~Copyable {
    var slot: Slot
    var resource: Resource
}

// MARK: - Tuples, functions and metatypes

public struct Tuples {
    var unlabeled: (Int, String)
    var labeled: (x: Int, y: Double)
    var partly: (Int, name: String, Bool)
    var nested: ((a: Int, b: Int), (Int, Int))
    var nothing: Void
}

public enum Failure: Error { case broken }

public struct Functions {
    var simple: (Int) -> String
    var throwing: () throws -> Void
    var typedThrowing: (Int) throws(Failure) -> Int
    var asynchronous: () async -> Int
    var asynchronousThrowing: (Int) async throws -> String
    var sendable: @Sendable (Int) -> Void
    var escapingAndInout: (@escaping () -> Void, inout Int) -> Void
    var borrowingResource: (borrowing Resource) -> Void
    var consumingResource: (consuming Resource) -> Void
    var borrowingAndConsuming: (borrowing String, consuming [Int]) -> Void
    var variadic: (Int...) -> Void
    var autoclosure: (@autoclosure () -> Bool) -> Void
    var cFunction: @convention(c) (Int32) -> Int32
    var block: @convention(block) (Int) -> Void
    var mainActor: @MainActor () -> Void
    var globalActor: @Background () -> Void
    var isolatedAny: @isolated(any) () async -> Void
    var sendingResult: () -> sending Root
    var sendingParameter: (sending Root) -> Void
    var nonsending: nonisolated(nonsending) () async -> Void
    var higherOrder: ((Int) -> Int) -> (String) -> Bool
    var optionalFunction: ((Int) -> Int)?
    var labeledTupleResult: () -> (x: Int, y: Int)
    var tupleArgument: ((Int, Int)) -> Void
}

public protocol Shape {}
public protocol Tagged {}
public protocol ClassShape: AnyObject {}

public struct Metatypes<Item> {
    var parameter: Item.Type
    var concrete: Int.Type
    var classType: Root.Type?
    var existentialType: (any Shape).Type
    var typeOfConforming: any Shape.Type
    var composedType: any (Shape & Tagged).Type
    var anything: Any.Type
    var anyObjectType: AnyObject.Type
}

// MARK: - Existentials

public protocol Source<Element> {
    associatedtype Element
}

public protocol Mapping<Key, Value> {
    associatedtype Key
    associatedtype Value
}

public struct Existentials {
    var anything: Any
    var object: AnyObject
    var one: any Shape
    var two: any Shape & Tagged
    var classAndProtocol: any Root & Shape
    var objectAndProtocol: any AnyObject & Shape
    var onePrimary: any Source<Int>
    var twoPrimary: any Mapping<String, Int>
    var classAndPrimary: any Root & Source<Int>
    var error: any Error
    var optionalError: (any Error)?
    var sendable: any Sendable
    var sendableShape: any Shape & Sendable
    var optionalPair: (any Shape & Tagged)?
}

// MARK: - Standard containers

public struct Containers {
    var twice: Int??
    var thrice: String???
    var array: [Int]
    var nestedArray: [[String?]]
    var dictionary: [String: [Int]]
    var set: Set<Int>
    var inline: InlineArray<4, UInt8>
    var range: Range<Int>
    var closedRange: ClosedRange<Double>
    var partialRange: PartialRangeFrom<Int>
    var pointer: UnsafePointer<Int>
    var rawPointer: UnsafeMutableRawPointer
    var buffer: UnsafeBufferPointer<UInt8>
    var opaquePointer: OpaquePointer
    var unmanaged: Unmanaged<Root>
    var result: Result<Int, Failure>
    var character: Character
    var substring: Substring
}

// MARK: - Objective-C interoperation

@objc public protocol Listener {
    func notify(_ value: Int)
}

@objc public class Bridged: NSObject {
    @objc var title: String = ""
    var listener: (any Listener)?
    weak var weakListener: (any Listener)?
}

public final class NativeObject: NSObject {
    var value = 0
}

public protocol Refreshing: NSObjectProtocol {
    func refresh()
}

public struct ObjectiveHolder {
    var listener: any Listener
    var optionalListener: (any Listener)?
    var refreshing: any Refreshing
    var both: any Listener & Refreshing
    var object: NSObject
    var string: NSString
    var copying: any NSCopying
}

// MARK: - Imported C types

public struct Imported {
    var point: CGPoint
    var rectangle: CGRect
    var size: CGSize?
    var transform: CGAffineTransform
    var color: CGColor
    var blendMode: CGBlendMode
    var bitmapInfo: CGBitmapInfo
    var comparison: ComparisonResult
    var compareOptions: NSString.CompareOptions
    var enumerationOptions: NSEnumerationOptions
    var range: NSRange
    var date: Date
    var url: URL
}

// MARK: - Names

public struct MetadataReaderMetadata {
    var metadataReader: Int
    var readerMetadata: String
}

public struct ReaderMetadataReader {
    var readerMetadataReader: MetadataReaderMetadata
}

public struct Caféteria {
    var naïveValue: Int
    var größe: Double
}

public struct 目録 {
    var 名前: String
    var café: Caféteria?
}

public struct Repeats {
    var one: Marker
    var two: Marker
    var three: Marker
    var list: [Marker]
    var other: [Marker]
    var table: [Marker: Marker]
    var again: [Marker: [Marker: Marker]]
    var run: (Marker, Marker, Marker, Marker, Marker)
    var mixed: (Int, Int, Int, String, String, Marker, Marker)
    var function: (Marker, Marker, Marker) -> (Marker, Marker)
    var doubled: (Outer.Middle.Inner, Outer.Middle.Inner, Outer.Middle.Marker, Outer.Middle.Marker)
    var numbers: (Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int, Int)
}
