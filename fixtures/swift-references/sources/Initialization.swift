// Types whose metadata the runtime completes, beside types whose metadata is whole in the file.
// `URL` and `Date` are resilient: their layout is known at run time only.
import Foundation

public enum Choice {
    case address(URL), moment(Date), number(Int), none
}

public enum Perhaps {
    case some(URL), nothing
}

public struct Holder {
    public var address: URL
    public var count: Int
}

public struct Box<Value> {
    public var value: Value
    public var count: Int
}

public enum Either<Value> {
    case value(Value), text(String), none
}

public enum Loaded {
    case number(Int), text(String), none
}

public struct Fixed {
    public var byte: Int8
    public var word: Int
}

public struct Empty {}
