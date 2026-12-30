// Plain types for the oldest supported deployment target. Compiled only, never run.
import Foundation

public struct Pair {
    var left: Int
    var right: String
}

public enum Colour {
    case red, green, blue
}

public enum Payload {
    case number(Int)
    case text(String)
}

public class Animal {
    var name: String = ""
    func sound() -> String { "" }
}

public final class Dog: Animal {
    var tricks: [String] = []
    override func sound() -> String { "woof" }
}

public final class Observer: NSObject {
    var pair: Pair?
    var colour: Colour = .red
}

extension Pair: Equatable {}
extension Colour: CustomStringConvertible {
    public var description: String { "colour" }
}
extension Dog: Identifiable {}

@main
public struct Program {
    public static func main() {
        let observer = Observer()
        observer.pair = Pair(left: 1, right: "a")
        print(Dog().sound(), observer.colour, Payload.number(2), observer.pair as Any)
    }
}
