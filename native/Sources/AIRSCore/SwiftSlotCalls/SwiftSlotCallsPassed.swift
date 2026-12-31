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
    /// One of the functions at these addresses (§5.4).
    case functions(Set<UInt64>)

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
        case (.functions(let a), .functions(let b)):
            let all = a.union(b)
            return all.count > limit ? .nothing : .functions(all)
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
    /// What the term gives that the function at `caller` passes: values, or what is passed to the caller and
    /// what a function gives back.
    func given(_ number: Int32, _ caller: UInt64, _ flow: SCFlow) -> SCFed {
        let own = valueWitnesses[caller]
        if let parameter = genericArgument(number, own, flow) {
            return SCFed(values: [parameter ? .otherType : .witness])
        }
        if isImportedMetadata(number, flow) || isBoxWord(number, caller, flow)
            || isSelfArgument(number, caller, flow) {
            return SCFed(values: [.otherType])
        }
        switch flow.terms[number] {
        case .address(let address) where tables.protocolWitness[address] != nil:
            return SCFed(values: [.tables([address])])
        case .address, .either, .returned:
            var fed = SCFed()
            functionSet(number, caller, flow, &fed)
            return fed
        case .witness:
            return SCFed(values: [.witness])
        case .metadata(.local(let type)):
            return SCFed(values: [.types([type: true])])
        case .metadata:
            return SCFed(values: [.otherType])
        case .object(.local(let type)):
            return SCFed(values: [.objects([type: true])])
        case .arg(let register):
            if register == 20, let receiver = receivers[caller] {
                return SCFed(values: [receiver.instance ? .objects([receiver.type: false])
                                      : .types([receiver.type: false])])
            }
            if let own, own.register == register {
                return SCFed(values: [own.type.map { .types([$0: true]) } ?? .otherType])
            }
            if internalStarts.contains(caller), SCCall.registers.contains(register) {
                return SCFed(nodes: [(.argument(SCArgument(function: caller, register: register)), false)])
            }
            return SCFed(values: [.nothing])
        default:
            return SCFed(values: [.nothing])
        }
    }

    /// The least solution of what all calls of the internal functions pass and of what every function gives
    /// back.
    mutating func solvePassed(_ calls: [(caller: UInt64, call: SCCall)],
                              _ functions: [(function: UInt64, exits: [SCExit], opaque: Bool)],
                              _ flow: SCFlow) throws {
        var found: [SCNode: SCPassed] = [:]
        var onward: [SCNode: [(node: SCNode, functionsOnly: Bool)]] = [:]
        var waiting: [SCNode] = []
        func add(_ value: SCPassed, _ to: SCNode) {
            let next = found[to].map { SCPassed.joined($0, value) } ?? value
            if found[to] != next {
                found[to] = next
                waiting.append(to)
            }
        }
        func feed(_ fed: SCFed, _ to: SCNode) {
            for value in fed.values { add(value, to) }
            for item in fed.nodes { onward[item.node, default: []].append((to, item.functionsOnly)) }
        }
        passingCalls = [:]
        for (caller, call) in calls where internalStarts.contains(call.target) {
            try resolver.work.add(values: call.terms.count)
            passingCalls[call.target, default: []].append((caller, call))
            for (position, register) in SCCall.registers.enumerated() {
                feed(given(call.terms[position], caller, flow),
                     .argument(SCArgument(function: call.target, register: register)))
            }
        }
        for (function, exits, opaque) in functions {
            try resolver.work.add(values: 1 + exits.count)
            for index in 0..<2 {
                let to = SCNode.result(SCResult(function: function, index: index))
                if opaque { add(.nothing, to); continue }
                for exit in exits {
                    switch exit {
                    case .returns(let first, let second):
                        var fed = SCFed()
                        functionSet(index == 0 ? first : second, function, flow, &fed)
                        feed(fed, to)
                    case .goes(let target):
                        onward[.result(SCResult(function: target, index: index)), default: []].append((to, false))
                    case .unknown:
                        add(.nothing, to)
                    }
                }
            }
        }
        while let from = waiting.popLast() {
            guard let value = found[from] else { continue }
            for item in onward[from] ?? [] {
                try resolver.work.add(values: 1)
                if item.functionsOnly, case .functions = value { add(value, item.node) }
                else { add(item.functionsOnly ? .nothing : value, item.node) }
            }
        }
        passed = [:]
        returnedValues = [:]
        for (node, value) in found {
            switch node {
            case .argument(let argument): passed[argument] = value
            case .result(let result): returnedValues[result] = value
            }
        }
    }
}
