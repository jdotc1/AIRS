import Foundation
import SwiftUI

public struct Point: Hashable { public var x: Int; public var y: Double }
public struct Pair<A, B> { public var first: A; public var second: B }
public protocol Named { var name: String { get } }
public struct Box<T> { var value: T? }

@inline(never) public func sink<T>(_ value: T) { print(value) }

public func nominals() { sink(Pair(first: 1, second: "a")); sink(Box<[Point]>(value: nil)); sink(Box<Pair<Int, Point>>(value: nil)) }
public func containers() {
  sink([Int: Pair<String, Point>]()); sink(Optional<Pair<Int, [Point]>>.none); sink([(Int, String)]())
  sink([Point?]()); sink(Set<Point>()); sink([[String: [Double]]]())
}
public func existentialNames() { sink([any Named]()); sink([any Error & Sendable]()); sink([Any.Type]()); sink([(Int) -> String]()) }
public func importedGenerics() {
  sink(Result<Int, any Error>.success(1)); sink(Measurement<UnitLength>(value: 1, unit: .meters)); sink(ClosedRange(uncheckedBounds: (1.0, 2.0)))
  sink(AttributedString("a").runs); sink(Data([1, 2]).map { $0 }); sink(stride(from: 0, to: 10, by: 2).map { $0 })
}
public func first() -> Int { var d: [String: Point] = [:]; d["a"] = Point(x: 1, y: 2); sink(d); let a: [Pair<Int, Int>] = [Pair(first: 1, second: 2)]; sink(a); return d.count + a.count }
public func second() -> Int { var d: [String: Pair<Int, Int>] = [:]; d["b"] = Pair(first: 3, second: 4); sink(d); let a: [Point] = [Point(x: 3, y: 4)]; sink(a); return d.count + a.count }
public func third() -> Int { var d: [Int: Box<String>] = [:]; d[1] = Box(value: "c"); sink(d); let a: [Box<Int>] = [Box(value: 2)]; sink(a); return d.count + a.count }
public func fourth() -> Int { var d: [Int: Box<Double>] = [:]; d[2] = Box(value: 1.5); sink(d); let a: [Box<Point>] = [Box(value: nil)]; sink(a); return d.count + a.count }

public struct Panel: View {
  @State private var count = 0
  let name: String
  public init(name: String) { self.name = name }
  public var body: some View {
    VStack { Text(name); Button("Add") { count += 1 }; if count > 3 { Image(systemName: "star") } else { Text("\(count)") } }
  }
}
public func panel() { sink(Panel(name: "n")); sink(Panel(name: "m").body) }
