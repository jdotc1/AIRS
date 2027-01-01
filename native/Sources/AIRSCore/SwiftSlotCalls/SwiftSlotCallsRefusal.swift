/// §5.4, refusal: the first condition that leaves a call without a pair or a closed set, and where it fails.

struct SCRefusalContext {
    var function: UInt64?
    var calls: [UInt64: SCSite] = [:]
    var before: [[Int]] = []
    /// The users of each write of x20 that was asked about.
    var users: [Int: SCUsers] = [:]
}

extension SCBuilding {
    /// `v`, or the arms of its selects.
    func arms(_ term: Int32, _ flow: SCFlow) -> [Int32] {
        if case .either(_, _, let first, let second) = flow.terms[term] {
            return arms(first, flow) + arms(second, flow)
        }
        return [term]
    }

    /// Why the set of `v` is not closed: the reason, and the number or address that `openDetail` gives.
    func openness(_ v: Int32, _ start: UInt64, _ flow: SCFlow) -> (reason: String, detail: UInt64?) {
        guard let leaf = arms(v, flow).first(where: { solved($0, start, flow) == nil })
        else { return ("candidateUnknown", nil) }
        switch flow.terms[leaf] {
        case .arg(let register):
            guard internalStarts.contains(start) else {
                return ("notInternal", UInt64(notInternal[start] ?? (unledStarts.contains(start) ? 6 : 5)))
            }
            let lowest = (passingCalls[start] ?? []).filter { item in
                guard let position = SCCall.registers.firstIndex(of: register) else { return false }
                let fed = given(item.call.terms[position], item.caller, flow)
                let values = fed.values.map(Optional.some) + fed.nodes.map { node -> SCPassed? in
                    switch node.node {
                    case .argument(let argument): passed[argument]
                    case .result(let result): returnedValues[result]
                    }
                }
                return values.contains { if case .functions? = $0 { false } else { true } }
            }.map(\.call.at).min()
            return ("callerUnknown", lowest)
        case .returned(let place, _):
            return ("resultUnknown", place)
        default:
            return ("candidateUnknown", nil)
        }
    }

    /// The refusal of the row of `site`. `entered` are the functions with another entry.
    mutating func refusal(_ site: SCSite, _ start: UInt64, _ body: SDBody,
                          _ uses: SCUses, _ entered: Set<Int>, _ program: SDProgram, _ flow: inout SCFlow,
                          stubs: [UInt64: String]) throws -> SwiftSlotCalls.Refusal {
        let v = site.target.term
        // A constant is no term of §3: the register holds nothing known.
        switch flow.terms[v] {
        case .unknown, .constant, .aligned: return .init(by: "targetUnknown")
        default: break
        }
        let witness = isWitnessForm(v, flow)
        let sibling = siblings(v, site.x20, flow) != nil
        // A loaded pair asks for x20 only out of kept memory (§5.4); a site that has its pair has x20 or needs none.
        var asksContext = sibling && !witness
        if asksContext && siblings(v, site.x20, flow) == .some("loaded") {
            asksContext = try !site.pair && isOutOfKeptMemory(site, body, start, uses, flow)
        }
        if asksContext {
            let unset = try unsetContext(site, body, start, uses, &flow, stubs: stubs)
            if unset.unset { return .init(by: "contextNotSet", at: unset.write) }
        }
        switch flow.terms[v] {
        case .arg, .returned, .either:
            guard plainButIA(site.target, flow) else { break }
            let open = openness(v, start, flow)
            var refusal = SwiftSlotCalls.Refusal(by: open.reason)
            if open.reason == "notInternal" {
                let condition = open.detail ?? 5
                refusal.condition = condition
                switch condition {
                case 1: refusal.at = waysIn[start]
                case 3: refusal.at = failingWords[start]
                case 5:
                    refusal.at = branchesTo[start]?.filter { item in
                        item.holder.map(entered.contains) ?? true
                    }.map(\.at).min()
                default: break
                }
            } else {
                refusal.at = open.detail
            }
            return refusal
        case .load(_, _, _, let at):
            if !sibling { return .init(by: "noSibling", at: at) }
        case .word(let at, _):
            if !sibling { return .init(by: "noSibling", at: at) }
        case .stackArg:
            if !sibling { return .init(by: "noSibling") }
        default:
            break
        }
        return .init(by: "noRule")
    }
}
