import Foundation

/// arm64e for macOS 11 states its fixups in chained pointer format 1.
public class GenC<T>: NSObject {
    var t: T
    public init(t: T) { self.t = t }
    @objc public func hi() {}
}
