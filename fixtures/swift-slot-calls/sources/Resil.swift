// A module of our own, built with library evolution. Its types are another module's types for Types.swift.
public struct Opaque { var a: Int; var b: String; public init() { a = 0; b = "" } }
@frozen public struct Fixed { public var a: Int; public var b: String; public init() { a = 0; b = "" } }
open class ResilientBase { public var base = 0; public init() {} }
open class GenericBase<T> { public var held: [T] = []; public init() {} }
