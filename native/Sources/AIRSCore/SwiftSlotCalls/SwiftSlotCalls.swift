import Foundation

/// The document `airs.swift-slot-calls`: which indirect branches call through a dispatch table, at which
/// offset, and which functions they can reach.
public struct SwiftSlotCalls: Equatable, Sendable {
    public static let kind = "airs.swift-slot-calls"
    public static let schemaVersion = 1
    public static let model = "swift-slot-calls-v26"
    public static let flowModel = "swift-slot-flow-v14"

    public struct Load: Equatable, Sendable {
        public var address: UInt64
        /// The other addresses of a joined load (§3), ascending; `address` is the lowest.
        public var also: [UInt64] = []
        public var kind: String
        public var offset: Int64

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address)
            b.list("also", also) { .string("0x" + String($0, radix: 16)) }
            b.put("kind", .string(kind)); b.put("offset", SwiftSlotCalls.signed(offset))
            return b.json
        }
    }

    /// §5.3: what a value witness call passes, and from where.
    public struct Convention: Equatable, Sendable {
        public struct Source: Equatable, Sendable {
            public var root: String
            public var register: Int?
            public var slot: Int64?
            public var symbol: String?
            public var function: UInt64?
            public var address: UInt64?
            public var index: Int?
            public var loads: [Int64] = []

            var json: SMJSON { json(at: nil) }

            func json(at call: UInt64?) -> SMJSON {
                var b = SMBuilder()
                b.address("at", call)
                b.put("root", .string(root)); b.number("register", register)
                if let slot { b.put("slot", SwiftSlotCalls.signed(slot)) }
                b.text("symbol", symbol)
                b.address("function", function); b.address("address", address)
                b.number("index", index)
                b.put("loads", .list(loads) { SwiftSlotCalls.signed($0) })
                return b.json
            }
        }

        public struct Kept: Equatable, Sendable {
            public var value: String
            public var slot: Int64
            public var stores: [UInt64]
            public var load: UInt64

            var json: SMJSON {
                var b = SMBuilder()
                b.put("value", .string(value)); b.put("slot", SwiftSlotCalls.signed(slot))
                b.put("stores", .list(stores) { .string("0x" + String($0, radix: 16)) }); b.address("load", load)
                return b.json
            }
        }

        public var role: String
        public var origin: String
        public var stackSize = false
        public var register: Int
        public var metadataFrom: Source
        public var kept: [Kept]

        var json: SMJSON {
            var b = SMBuilder()
            b.put("role", .string(role)); b.put("origin", .string(origin)); b.flag("stackSize", stackSize)
            b.put("register", .integer(UInt64(register))); b.put("metadataFrom", metadataFrom.json)
            b.put("kept", .list(kept) { $0.json })
            return b.json
        }
    }

    /// §8.2: with which key and modifier an authenticated branch checks the pointer that it takes.
    public struct Signed: Equatable, Sendable {
        /// The address that is part of the modifier: `offset` added to what `base` leads to.
        public struct Address: Equatable, Sendable {
            public var offset: Int64
            public var base: Convention.Source
        }

        /// `IA` or `IB`.
        public var key: String
        /// Nil where the constant is not known; `constantReason` then says why.
        public var constant: Int?
        /// Nil where it is not known whether an address is part of the modifier.
        public var address: Bool?
        public var constantReason: String?
        public var addressFrom: Address?

        /// §8.2, rows without a reading: what the word of a branch of this `form` states alone, or nil.
        init?(wordAlone form: String) {
            guard form != "blr", form != "br" else { return nil }
            key = form.hasPrefix("blrab") || form.hasPrefix("brab") ? "IB" : "IA"
            if form.hasSuffix("z") {
                constant = 0
                address = false
            } else {
                constantReason = "otherEntry"
            }
        }

        init(key: String, constant: Int?, address: Bool?) {
            self.key = key
            self.constant = constant
            self.address = address
        }

        var json: SMJSON {
            var b = SMBuilder()
            b.put("key", .string(key))
            b.put("constant", constant.map { .integer(UInt64($0)) } ?? .null)
            b.put("address", address.map { .bool($0) } ?? .null)
            b.text("constantReason", constantReason)
            if let from = addressFrom {
                var a = SMBuilder()
                a.put("offset", SwiftSlotCalls.signed(from.offset))
                a.put("root", .string(from.base.root)); a.number("register", from.base.register)
                if let slot = from.base.slot { a.put("slot", SwiftSlotCalls.signed(slot)) }
                a.address("address", from.base.address); a.number("index", from.base.index)
                a.put("loads", .list(from.base.loads) { SwiftSlotCalls.signed($0) })
                b.put("addressFrom", a.json)
            }
            return b.json
        }
    }

    /// One site. The keys of a proven row are written when `state` is `proven`.
    /// A row with the state `jumpTable` has its table and the addresses of its cases.
    public struct Call: Equatable, Sendable {
        public var address: UInt64
        public var function: UInt64
        public var form: String
        public var state = "unknown"
        public var tailCall = false
        public var reason: String?
        public var refusal: Refusal?
        /// Of a `function` row (§5.4).
        public var pair: String?
        public var call: String?
        public var context: String?
        /// Of a loaded pair: the function also uses the word in x20 otherwise.
        public var contextAlsoRead = false
        public var contextBy: String?
        public var contextFrom: String?
        /// Of a loaded pair (§5.4): where x20 was loaded from, or why that is not said.
        public var contextSource: ContextSource?
        public var contextSourceReason: String?
        /// Of an `indicated` row (§4): the witness, and where the metadata came from or why that is not said.
        public var role: String?
        public var metadataFrom: Convention.Source?
        /// With `root` `result`: the address of the call.
        public var metadataAt: UInt64?
        public var metadataFromReason: String?
        public var table: String?
        public var basis: String?
        public var offset: Int64?
        public var base: UInt64?
        /// Two or more descriptors, when what callers pass is one of them (§5.2).
        public var bases: [UInt64] = []
        public var baseSymbol: String?
        public var baseReason: String?
        public var exact: Bool?
        public var loads: [Load] = []
        public var jumpTable: UInt64?
        public var targets: [String] = []
        /// The fixed imports of a `function` row whose pointer every caller states.
        public var symbols: [String] = []
        public var closed: Bool?
        public var complete: Bool?
        public var openReason: String?
        /// An address for every reason but `notInternal`, which has the number of a condition.
        public var openDetail: UInt64?
        public var convention: Convention?
        public var conventionReason: String?
        public var record: String?
        public var isSelf = false
        public var errorCleared = false
        public var errorTested = false
        public var discriminator: Int?
        /// §8.2: of a row whose branch authenticates, whatever its state. Held in a list of one or none, so that
        /// the many rows without it do not grow by its size.
        public var signed: Signed? {
            get { signatures.first }
            set { signatures = newValue.map { [$0] } ?? [] }
        }
        private var signatures: [Signed] = []
        public var symbol: String?
        public var target: UInt64?
        /// §5.5: of a row that is proven way by way, what differs on each way, ascending by `at`.
        public var ways: [Way] = []
        /// §8.1: of an unknown row, what it states under an assumption.
        public var likely: SwiftLikely?

        var json: SMJSON {
            var b = SMBuilder()
            b.address("address", address); b.address("function", function); b.put("form", .string(form))
            b.put("state", .string(state)); b.flag("tailCall", tailCall); b.text("reason", reason)
            if let refusal { b.put("refusal", refusal.json) }
            b.text("pair", pair); b.text("call", call); b.text("context", context)
            b.flag("contextAlsoRead", contextAlsoRead); b.text("contextBy", contextBy); b.text("contextFrom", contextFrom)
            if let contextSource { b.put("contextSource", contextSource.json) }
            b.text("contextSourceReason", contextSourceReason); b.text("role", role)
            if let metadataFrom { b.put("metadataFrom", metadataFrom.json(at: metadataAt)) }
            b.text("metadataFromReason", metadataFromReason); b.text("table", table); b.text("basis", basis)
            if let offset { b.put("offset", SwiftSlotCalls.signed(offset)) }
            b.address("base", base)
            b.list("bases", bases) { .string("0x" + String($0, radix: 16)) }
            b.text("baseSymbol", baseSymbol); b.text("baseReason", baseReason)
            if let exact { b.put("exact", .bool(exact)) }
            b.list("loads", loads) { $0.json }
            b.address("jumpTable", jumpTable)
            if state == "proven" || state == "jumpTable" || closed != nil || complete != nil {
                b.put("targets", .list(targets) { .string($0) })
            }
            b.list("symbols", symbols) { .string($0) }
            if let closed { b.put("closed", .bool(closed)) }
            if let complete { b.put("complete", .bool(complete)) }
            b.text("openReason", openReason)
            if let openDetail {
                if openReason == "notInternal" { b.put("openDetail", .integer(openDetail)) }
                else { b.address("openDetail", openDetail) }
            }
            if let convention { b.put("convention", convention.json) }
            b.text("conventionReason", conventionReason); b.text("record", record); b.flag("self", isSelf)
            b.flag("errorCleared", errorCleared); b.flag("errorTested", errorTested)
            b.number("discriminator", discriminator)
            if let signed { b.put("signed", signed.json) }
            b.text("symbol", symbol); b.address("target", target)
            b.list("ways", ways) { $0.json }
            if let likely { b.put("likely", likely.json) }
            return b.json
        }
    }

    /// §5.5: one way into the place where paths meet, with the keys that are not the same for every way.
    public struct Way: Equatable, Sendable {
        /// The address of the last word of the way's block.
        public var at: UInt64
        /// Of a way that stands behind others: the address of each way that it took the place of, in the order
        /// in which they run.
        public var then: [UInt64] = []
        public var targets: [String]?
        public var closed: Bool?
        public var openReason: String?
        public var basis: String?
        public var base: UInt64?
        public var bases: [UInt64] = []
        public var baseSymbol: String?
        public var baseReason: String?
        public var exact: Bool?
        public var convention: Convention?
        public var conventionReason: String?
        public var loads: [Load] = []

        var json: SMJSON {
            var b = SMBuilder()
            b.address("at", at)
            b.list("then", then) { .string("0x" + String($0, radix: 16)) }
            if let targets { b.put("targets", .list(targets) { .string($0) }) }
            if let closed { b.put("closed", .bool(closed)) }
            b.text("openReason", openReason); b.text("basis", basis); b.address("base", base)
            b.list("bases", bases) { .string("0x" + String($0, radix: 16)) }
            b.text("baseSymbol", baseSymbol); b.text("baseReason", baseReason)
            if let exact { b.put("exact", .bool(exact)) }
            if let convention { b.put("convention", convention.json) }
            b.text("conventionReason", conventionReason)
            b.list("loads", loads) { $0.json }
            return b.json
        }
    }

    /// §5.4: the load that gave the context of a loaded pair.
    public struct ContextSource: Equatable, Sendable {
        public var at: UInt64
        public var offset: Int64?
        /// The base of the load; nil when it has no source.
        public var base: Convention.Source?

        var json: SMJSON {
            var b = SMBuilder()
            b.address("at", at)
            if let offset { b.put("offset", SwiftSlotCalls.signed(offset)) }
            guard let base else { return b.json }
            b.put("root", .string(base.root)); b.number("register", base.register)
            if let slot = base.slot { b.put("slot", SwiftSlotCalls.signed(slot)) }
            b.address("address", base.address); b.number("index", base.index)
            b.put("loads", .list(base.loads) { SwiftSlotCalls.signed($0) })
            return b.json
        }
    }

    /// §5.4: why a call has no pair or no closed set.
    public struct Refusal: Equatable, Sendable {
        public var by: String
        /// The number of the condition of §5.2, with `notInternal`.
        public var condition: UInt64?
        public var at: UInt64?

        var json: SMJSON {
            var b = SMBuilder()
            b.put("by", .string(by))
            if let condition { b.put("condition", .integer(condition)) }
            b.address("at", at)
            return b.json
        }
    }

    public struct Counts: Equatable, Sendable {
        public var sites = 0
        public var outsideFunctions = 0
        public var state: [String: Int] = [:]
        public var reason: [String: Int] = [:]
        public var table: [String: Int] = [:]
        public var closed = 0
        public var open = 0
        public var function: [String: Int] = [:]
        public var functionClosed = 0
        public var functionOpen = 0
        public var functionComplete = 0
        /// §5.5: the rows with `ways`.
        public var ways = 0
        /// §8.1: the rows with a `likely`; in the counts above they are unknown.
        public var likely = 0
        /// §8.2: the rows with `signed`, by `key` and then by `form`.
        public var signed: [String: [String: Int]] = [:]

        var json: SMJSON {
            func map(_ values: [String: Int]) -> SMJSON { .object(values.mapValues { .integer(UInt64($0)) }) }
            var values: [String: SMJSON] = ["sites": .integer(UInt64(sites)), "outsideFunctions": .integer(UInt64(outsideFunctions)),
                            "state": map(state), "reason": map(reason), "table": map(table),
                            "closed": .integer(UInt64(closed)), "open": .integer(UInt64(open)),
                            "function": map(function), "functionClosed": .integer(UInt64(functionClosed)),
                            "functionOpen": .integer(UInt64(functionOpen)),
                            "functionComplete": .integer(UInt64(functionComplete))]
            if ways > 0 { values["ways"] = .integer(UInt64(ways)) }
            if likely > 0 { values["likely"] = .integer(UInt64(likely)) }
            if !signed.isEmpty { values["signed"] = .object(signed.mapValues(map)) }
            return .object(values)
        }
    }

    public var image: SwiftMetadataImageInfo
    public var counts = Counts()
    public var calls: [Call] = []

    init(image: SwiftMetadataImageInfo) { self.image = image }

    static func signed(_ value: Int64) -> SMJSON {
        value < 0 ? .negative(value.magnitude) : .integer(UInt64(value))
    }

    private var head: [(key: String, value: SMJSON)] {
        [("kind", .string(Self.kind)), ("schemaVersion", .integer(UInt64(Self.schemaVersion))),
         ("model", .string(Self.model)), ("flowModel", .string(Self.flowModel)),
         ("slotModel", .string(SwiftDispatchSlots.model)), ("metadataModel", .string(SwiftMetadataDocument.model)),
         ("functionModel", .string(SwiftFunctionMap.model)), ("image", image.json), ("counts", counts.json)]
    }

    var json: SMJSON { .fields(head + [("calls", .list(calls) { $0.json })]) }

    public func canonicalData() -> Data {
        var output: [UInt8] = []
        json.write(into: &output)
        output.append(10)
        return Data(output)
    }

    /// The document as JSON lines: one for the image, then one for each call.
    public func lines() -> Data {
        var output: [UInt8] = []
        func line(_ fields: [(key: String, value: SMJSON)]) {
            SMJSON.fields(fields).write(into: &output)
            output.append(10)
        }
        line([("row", .string("image"))] + head)
        for call in calls {
            guard case .fields(var fields) = call.json else { continue }
            fields.append(("row", .string("call")))
            if let uuid = image.uuid { fields.append(("image", .string(uuid))) }
            line(fields)
        }
        return Data(output)
    }
}
