// A second file with a private type of the same name as one in Parents.swift.
private struct X { var text = "" }

public func other() -> Any { X() }
