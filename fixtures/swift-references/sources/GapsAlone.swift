// No type and no protocol of its own: even the module's descriptor is in no list.
extension Sequence {
    public func twice() -> some Sequence { [self, self] }
    public func again<Other: Sequence>(_ other: Other) -> some Sequence { other }
}
