/// §5.2: what the callers of a function pass to it.

/// What is passed in one register. No value at all is no answer yet.
enum SCPassed: Equatable {
    case nothing
    case tables(Set<UInt64>)
    case witness
    /// Types of this image, each exact or not.
    case types([UInt64: Bool])
    /// `types({other})`: some type that is not known. It absorbs every other set of types.
    case otherType
    /// Instances of classes of this image, each exact or not.
    case objects([UInt64: Bool])

    private static let limit = 64

    static func joined(_ first: SCPassed, _ second: SCPassed) -> SCPassed {
        switch (first, second) {
        case (.tables(let a), .tables(let b)):
            let all = a.union(b)
            return all.count > limit ? .witness : .tables(all)
        case (.tables, .witness), (.witness, .tables), (.witness, .witness):
            return .witness
        case (.types(let a), .types(let b)):
            let all = a.merging(b) { $0 && $1 }
            return all.count > limit ? .otherType : .types(all)
        case (.otherType, .types), (.types, .otherType), (.otherType, .otherType):
            return .otherType
        case (.objects(let a), .objects(let b)):
            let all = a.merging(b) { $0 && $1 }
            return all.count > limit ? .nothing : .objects(all)
        default:
            return .nothing
        }
    }
}

/// A register of an internal function.
struct SCArgument: Hashable {
    let function: UInt64
    let register: Int
}

extension SCBuilding {
    /// What the term gives that the function at `caller` passes: a value, or what is passed to the caller.
    private func given(_ number: Int32, _ caller: UInt64, _ hidden: Set<UInt64>,
                       _ flow: SCFlow) -> (value: SCPassed?, from: SCArgument?) {
        let own = valueWitnesses[caller]
        if let parameter = genericArgument(number, own, flow) {
            return (parameter ? .otherType : .witness, nil)
        }
        switch flow.terms[number] {
        case .address(let address) where tables.protocolWitness[address] != nil:
            return (.tables([address]), nil)
        case .witness:
            return (.witness, nil)
        case .metadata(.local(let type)):
            return (.types([type: true]), nil)
        case .metadata:
            return (.otherType, nil)
        case .object(.local(let type)):
            return (.objects([type: true]), nil)
        case .arg(let register):
            if register == 20, let receiver = receivers[caller] {
                return (receiver.instance ? .objects([receiver.type: false])
                        : .types([receiver.type: false]), nil)
            }
            if let own, own.register == register {
                return (own.type.map { .types([$0: true]) } ?? .otherType, nil)
            }
            if hidden.contains(caller), SCCall.registers.contains(register) {
                return (nil, SCArgument(function: caller, register: register))
            }
            return (.nothing, nil)
        default:
            return (.nothing, nil)
        }
    }

    /// The least solution over all calls of the internal functions.
    mutating func solvePassed(_ calls: [(caller: UInt64, call: SCCall)], _ hidden: Set<UInt64>,
                              _ flow: SCFlow) throws {
        var found: [SCArgument: SCPassed] = [:]
        var onward: [SCArgument: [SCArgument]] = [:]
        var waiting: [SCArgument] = []
        func add(_ value: SCPassed, _ to: SCArgument) {
            let next = found[to].map { SCPassed.joined($0, value) } ?? value
            if found[to] != next {
                found[to] = next
                waiting.append(to)
            }
        }
        for (caller, call) in calls where hidden.contains(call.target) {
            try resolver.work.add(values: call.terms.count)
            for (position, register) in SCCall.registers.enumerated() {
                let to = SCArgument(function: call.target, register: register)
                let source = given(call.terms[position], caller, hidden, flow)
                if let value = source.value { add(value, to) }
                if let from = source.from { onward[from, default: []].append(to) }
            }
        }
        while let from = waiting.popLast() {
            guard let value = found[from] else { continue }
            for to in onward[from] ?? [] {
                try resolver.work.add(values: 1)
                add(value, to)
            }
        }
        passed = found
    }
}
