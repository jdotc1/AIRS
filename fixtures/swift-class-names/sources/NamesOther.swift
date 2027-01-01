private class Twin { func second() -> Int { 10 } }
public func makeSecond() -> AnyObject { Twin() }
