import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native slot call reader against the documents and tables of `fixtures/swift-slot-calls`, and the
/// accounting of §9.6 on each of its images.
final class SwiftSlotCallsTests: XCTestCase {
    /// Two spellings of one character are two names (`tests/test_swift_slot_calls_tables.py` has the same case).
    func testAComposedAndADecomposedSymbolAreTwoSymbols() throws {
        let image = try SMImage(Self.image("callers-c-o"))
        let got = try XCTUnwrap(image.sections.first { $0.name == Array("__got".utf8) })
        let data = try XCTUnwrap(image.sections.first { $0.name == Array("__data".utf8) })
        let composed = "$s4Caf\u{e9}VN", decomposed = "$s4Cafe\u{301}VN"
        var work = SMWork()
        let found = try SCMetadataImports(image, [data.address: composed, got.address: decomposed], &work)
        XCTAssertEqual(found.fixed, [SMBytes(decomposed)])
        XCTAssertFalse(found.fixed.contains(SMBytes(composed)))
        // Neither do a prefix and a suffix join a combining character to the letter before it.
        XCTAssertTrue(SMBytes.begins("$s\u{301}", "$s"))
        XCTAssertEqual(SMBytes.ascii("\u{212a}"), "")
    }

    /// §3: the letters of a coroutine accessor belong to no identifier, suffix or run of substitutions, and a
    /// run of digits of any length is read without a number that overflows.
    func testTheLettersOfACoroutineAccessorBelongToNothingElse() {
        for name in ["$s4main1PV1xSivM", "$s4main1PV1xSivr", "$s4main1PVyS2iciMZ", "$s4main1CC1xSivMTj",
                     "$s4main1CCyS2icirZTj"] {
            XCTAssertTrue(SCFlow.isCoroutineAccessor(name), name)
        }
        let digits = String(repeating: "9", count: 100_000)
        XCTAssertTrue(SCFlow.isCoroutineAccessor("$s" + digits + "SivM"))
        for name in ["$s4main3ivM", "$s4main5ivMTj", "$s4main1PV1xSivM.resume.0", "$s4main1PV1xSivg",
                     "$s4main1PVA2ivM", "$s4main13ivM", "$s" + digits + "3ivM", "s4main1PV1xSivM"] {
            XCTAssertFalse(SCFlow.isCoroutineAccessor(name), name)
        }
    }

    /// §3, "Where a page goes": what follows a function that falls through its end can take x30 too.
    func testAPageThatFallsOutOfItsFunctionIsAskedAbout() {
        for register in [9, 30] {
            // ADRP Xn, then a NOP, which is the last word.
            let words: [UInt32] = [0x9000_0000 | UInt32(register), 0xd503_201f]
            let body = SDBody(start: 0x1000, count: 2, word: { words[$0] }, isData: { _ in false })
            for takes in [true, false] {
                var visited = 0
                let found = SCPages.reached(body, 0, [:], handled: false, &visited) {
                    takes && $0 == 0x1008 && $1 == register
                }
                XCTAssertEqual(found, takes ? nil : [])
            }
        }
    }

    /// §3: a section can declare a whole word when fewer than four of its bytes are mapped.
    func testPageWalkIgnoresShortMappedTails() throws {
        var image = try SMImage(Self.image("synthetic-signed"))
        let text = try XCTUnwrap(image.sections.first { $0.name == Array("__text".utf8) })
        let region = try XCTUnwrap(image.region(text.address))
        let end = text.address + UInt64(region.available)
        let program = SDProgram(starts: [], body: { _ in
            SDBody(start: 0, count: 0, word: { _ in 0 }, isData: { _ in false })
        }, stubs: [:])
        let flow = SCFlow(program: program, accessors: [:], stubs: [:], metadata: [:], classes: [],
                          witnesses: [], tableJumps: [:], possible: [:], asynchronous: [], generics: [:],
                          helpers: [], arm64e: true)
        for left in 1...3 {
            let tail = end - UInt64(left)
            XCTAssertEqual(image.region(tail)?.available, left)
            image.sections = [SMSection(segmentName: text.segmentName, name: text.name, address: tail,
                                        size: 4, segment: text.segment, flags: text.flags), text]
            var resolver = SMReading(image).resolver
            var walk = SCTakes(image, program, end, [])
            XCTAssertFalse(try walk.takes((end + 3) & ~3, 30, flow, &resolver))
            // The ordinary first word is RET X30.
            XCTAssertTrue(try walk.takes(text.address, 30, flow, &resolver))
        }
    }

    /// §3: a load or a sum on `resume(s)` is nothing known.
    func testNothingIsBuiltOnAResumedAccessor() {
        var terms = SCTerms()
        let resume = terms.number(.resume(SMBytes("$s4main1PV1xSivM")))
        XCTAssertNotEqual(resume, 0)
        XCTAssertTrue(terms.canBeSigned(resume))
        XCTAssertEqual(terms.number(.plus(resume, 8)), 0)
        XCTAssertEqual(terms.number(.load(base: resume, set: 0, offset: 0, at: 0x1000)), 0)
    }

    /// §8.1, `contextKeepsTables`: where two parts lead to one, a slot stays when both have it, with the term
    /// that joins theirs; an address of the context that only some paths have has no number.
    func testSlotsOfTheContextAreMetAsWherePathsMeet() {
        var terms = SCTerms(), reloads = SCReloads()
        let metadata = terms.number(.metadata(.local(0x10)))
        func table(_ at: UInt64) -> Int32 { terms.number(.load(base: metadata, set: 0, offset: -8, at: at)) }
        let first = table(0x100), second = table(0x200)
        XCTAssertTrue(terms.isContextTable(first))
        let word = terms.number(.load(base: first, set: 0, offset: 8, at: 0x104))
        XCTAssertTrue(terms.isContextTable(word))
        XCTAssertFalse(terms.isContextTable(metadata))
        let isa = terms.number(.load(base: metadata, set: 0, offset: 0, at: 0x108))
        XCTAssertFalse(terms.isContextTable(isa))
        var mine = SCContextSlots(), theirs = SCContextSlots()
        mine.set(SCValue(term: first), at: 24)
        mine.set(SCValue(term: first), at: 16)
        theirs.set(SCValue(term: second), at: 16)
        theirs.set(SCValue(term: second), at: 40)
        XCTAssertTrue(mine.meet(theirs, &reloads, &terms))
        XCTAssertEqual(mine.slots.map(\.offset), [16])
        XCTAssertTrue(terms.isJoined(mine.slots[0].value.term))
        XCTAssertFalse(mine.meet(mine, &reloads, &terms))
        mine.remove(from: 23, bytes: 1)
        XCTAssertTrue(mine.slots.isEmpty)
        let here = terms.number(.context(0)), there = terms.number(.context(8))
        XCTAssertEqual(terms.merge(here, here), here)
        let either = terms.merge(here, there)
        XCTAssertEqual(terms[either], .inContext)
        let some = terms.merge(here, metadata), none = terms.merge(0, there)
        XCTAssertEqual(terms[some], .inContext)
        XCTAssertEqual(terms[none], .inContext)
        XCTAssertEqual(terms.merge(metadata, table(0x300)), 0)
    }

    /// §8.1: a context address that a call is handed bans 40 bytes from it, one that is stored its slot alone.
    /// §8.1: the x22 that a call leaves is not kept through what runs again.
    func testTheKeptRegisterOfACallForgetsWhatRunsAgain() {
        var terms = SCTerms()
        let old = terms.number(.returned(at: 0x100, index: 0)), other = terms.number(.arg(22))
        var kept = SCKeptRegisters()
        kept.push(SCValue(term: other))
        kept.push(SCValue(term: old))
        kept.forget { $0.term == old }
        XCTAssertEqual(kept.pop().term, 0)
        XCTAssertEqual(kept.pop().term, other)
    }

    func testSlotsThatGoOutAreNeverSet() {
        var reading = SCContextReading()
        reading.handed = [48]
        reading.stored = [16]
        XCTAssertEqual([16, 24, 40, 48, 80, 87, 88].filter { !reading.isBanned($0) }, [24, 40, 88])
    }

    /// §8.1: compiled async functions. A continuation part loads a table that an earlier part stored, and so does a
    /// return part, which first takes its own context out of that of the function that it called.
    func testTablesThatThePartsKeepInTheContextGiveLikelyRows() throws {
        try XCTSkipUnless(Self.exists("images"), "There are no images.")
        let document = try SwiftSlotCallsReader().read(Self.image("suspended-o"))
        func loads(_ address: UInt64) -> String? {
            guard let likely = document.calls.first(where: { $0.address == address })?.likely,
                  likely.by == SwiftLikely.contextAssumption else { return nil }
            var output: [UInt8] = []
            likely.json.write(into: &output)
            let text = String(decoding: output, as: UTF8.self)
            guard let from = text.range(of: "\"asyncContext\":["),
                  let to = text.range(of: "]", range: from.upperBound..<text.endIndex) else { return nil }
            return String(text[from.upperBound..<to.lowerBound])
        }
        XCTAssertEqual(loads(0x44b4), #"{"load":"0x4454","slot":152,"value":"table"},"#
            + #"{"load":"0x44a4","slot":152,"value":"table"}"#)
        XCTAssertEqual(loads(0x3a7c), #"{"load":"0x3a5c","slot":96,"value":"table"}"#)
        // A row that no load from a slot gave has no `likely` of this assumption.
        let context = document.calls.filter { $0.likely?.by == SwiftLikely.contextAssumption }
        XCTAssertFalse(context.contains { loads($0.address)?.isEmpty != false })
    }

    /// §3, joined loads: which two terms are one, and what is nothing known.
    func testLoadsThatAreEqualButForTheirAddressesAreJoined() {
        var terms = SCTerms()
        let metadata = terms.number(.metadata(.local(0x10)))
        func load(_ base: Int32, _ offset: Int64, _ at: UInt64) -> Int32 {
            terms.number(.load(base: base, set: 0, offset: offset, at: at))
        }
        func addresses(_ term: Int32) -> [UInt64] {
            guard case .load(_, let set, _, let at) = terms[term] else { return [] }
            return terms.addresses(set, at)
        }
        // The table, and a word of it: equal terms, and two addresses in either order.
        let first = load(metadata, -8, 0x100), second = load(metadata, -8, 0x200)
        XCTAssertEqual(terms.join(first, first), first)
        XCTAssertFalse(terms.isJoined(first))
        let table = terms.join(second, first)
        XCTAssertEqual(addresses(table), [0x100, 0x200])
        XCTAssertTrue(terms.isJoined(table))
        XCTAssertEqual(terms.join(first, second), table)
        XCTAssertEqual(terms.join(table, first), table)
        let word = terms.join(load(first, 8, 0x104), load(second, 8, 0x204))
        XCTAssertEqual(addresses(word), [0x104, 0x204])
        guard case .load(let under, _, _, _) = terms[word] else { return XCTFail("no load") }
        XCTAssertEqual(under, table)
        // The tables differ and the word is loaded at one place; the term stays joined.
        let shared = terms.join(load(first, 8, 0x300), load(second, 8, 0x300))
        XCTAssertEqual(addresses(shared), [0x300])
        XCTAssertTrue(terms.isJoined(shared))
        // ADD on a joined table, LDRSW and ADD on a joined word, and what AUT or MOVK would build: nothing.
        XCTAssertEqual(terms.number(.plus(table, 16)), 0)
        let relative = terms.number(.offset(word))
        XCTAssertEqual(relative, 0)
        XCTAssertEqual(terms.number(.code(word)), 0)
        XCTAssertEqual(terms.number(.half(word)), 0)
        XCTAssertEqual(terms.number(.blend(table, 0x2e3f)), 0)
        XCTAssertEqual(load(word, 16, 0x400), 0)
        XCTAssertFalse(terms.canBeSigned(table))
        XCTAssertFalse(terms.canBeSigned(word))
        XCTAssertTrue(terms.canBeSigned(first))
        let loaded = load(table, 16, 0x400)
        XCTAssertTrue(terms.isJoined(loaded))
        // Eight addresses and not nine.
        var joined = first
        for place in 1..<8 { joined = terms.join(joined, load(metadata, -8, 0x100 + UInt64(place))) }
        XCTAssertEqual(addresses(joined).count, 8)
        XCTAssertEqual(terms.join(joined, load(metadata, -8, 0x900)), 0)
        // Two types, two offsets, a sum, metadata of no type, and another innermost term.
        let other = terms.number(.metadata(.local(0x20)))
        XCTAssertEqual(terms.join(first, load(other, -8, 0x200)), 0)
        XCTAssertEqual(terms.join(load(first, 8, 0x104), load(second, 16, 0x204)), 0)
        XCTAssertEqual(terms.join(load(metadata, 16, 0x100), load(metadata, 16, 0x200)), 0)
        XCTAssertEqual(terms.join(terms.number(.plus(first, 8)), terms.number(.plus(second, 8))), 0)
        let none = terms.number(.metadata(.unnamed))
        XCTAssertEqual(addresses(terms.join(load(none, -8, 0x100), load(none, -8, 0x200))), [0x100, 0x200])
        let argument = terms.number(.arg(0))
        XCTAssertEqual(terms.join(load(argument, -8, 0x100), load(argument, -8, 0x200)), 0)
        XCTAssertEqual(terms.join(load(load(argument, -8, 0x100), 8, 0x104),
                                  load(load(argument, -8, 0x200), 8, 0x204)), 0)
    }

    private struct Digests: Decodable {
        let images: [String: String]
        let cases: [String: String]
        let changed: [SwiftTables.ChangedCopy]
    }

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-slot-calls")

    private static func exists(_ path: String) -> Bool {
        FileManager.default.fileExists(atPath: folder.appendingPathComponent(path).path)
    }

    private static func image(_ name: String) throws -> [UInt8] {
        if name.hasPrefix("metadata/") {
            return try SwiftMetadataFixtures.image(String(name.dropFirst("metadata/".count)))
        }
        return Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftSlotCallsReader().read(bytes).canonicalData()
    }

    private static func files(_ path: String, _ suffix: String) throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: folder.appendingPathComponent(path).path)
            .filter { $0.hasSuffix(suffix) }.map { String($0.dropLast(suffix.count)) }.sorted()
    }

    /// §3, *Names*: a name ends behind its zero, a symbolic reference takes 4 bytes more, and what holds another
    /// byte or has no zero is none.
    func testNamesOfATypeReferenceSectionAndTheWordsInThem() {
        func names(_ bytes: [UInt8]) -> [Range<Int>] { SCNames.read(bytes.count) { bytes[$0] } }
        XCTAssertEqual(names([0, 0, 0x53, 0x69, 0, 0, 0xff, 0]), [2..<5, 6..<8])
        XCTAssertEqual(names([0x01, 0, 0, 0, 0, 0x47, 0]), [0..<7])
        // 0x80 stands in no name: the next is looked for behind the next zero, also one of a reference.
        XCTAssertEqual(names([0x01, 0x41, 0, 0x42, 0x43, 0x80, 0, 0x41, 0]), [7..<9])
        XCTAssertEqual(names([0x41, 0x18, 0x41, 0, 0x42, 0]), [4..<6])
        XCTAssertEqual(names([0x41, 0, 0x42, 0x42]), [0..<2])
        XCTAssertEqual(names([0x17, 1, 2]), [])
        let found = names([0x41, 0x41, 0x41, 0x41, 0x41, 0x41, 0, 0x41, 0x41, 0])
        var next = 0
        XCTAssertEqual([0, 4, 8].map { SCNames.holds(found, $0, &next) }, [true, false, false])
    }

    /// §3, *stretches*: a way back goes on until it has its words.
    func testAStretchAsksForMoreWordsUntilItHasThem() {
        let load: UInt32 = 0xf940_06c1, branchIf: UInt32 = 0x5400_0041, jump: UInt32 = 0xd61f_0020
        let frame: UInt32 = 0xa8c1_7bfd, nop: UInt32 = 0xd503_201f, other: UInt32 = 0xf940_0521
        func found(_ words: [UInt32], from first: Int, stores: Bool = false, arm64e: Bool = false)
            -> SCStretch.Found {
            let body = SDBody(start: 0x1000, count: words.count, word: { words[$0] }, isData: { _ in false })
            let site = words.count - 1
            return SCStretch(blocks: [first], words: (first..<site).reversed())
                .asyncReturn(body, site, stores, [], arm64e: arm64e)
        }
        let words = [load, branchIf, jump]
        XCTAssertEqual(found(words, from: 2), .wantsMore)
        XCTAssertEqual(found(words, from: 0), .met)
        // The frame is given back behind the conditional branch, or not at all.
        XCTAssertEqual(found(words, from: 0, stores: true), .fails)
        XCTAssertEqual(found([load, branchIf, frame, jump], from: 0, stores: true), .met)
        XCTAssertEqual(found([frame, load, jump], from: 1, stores: true), .wantsMore)
        // A load from another base waits for the move from x22 in front of it.
        XCTAssertEqual(found([other, jump], from: 0), .wantsMore)
        XCTAssertEqual(found([0xaa16_03e9, other, jump], from: 0), .met)
        XCTAssertEqual(found([nop, 0xaa00_03e9, other, jump], from: 0), .fails)
        // Another writer of the target ends it, and arm64e takes no plain `BR`.
        XCTAssertEqual(found([0xaa02_03e1, jump], from: 0), .wantsMore)
        XCTAssertEqual(found([0xd280_0001, jump], from: 0), .fails)
        XCTAssertEqual(found(words, from: 0, arm64e: true), .fails)
    }

    /// §5.5: a row whose `v` is joined keeps its convention where the ways do not give one convention.
    func testAJoinedRowKeepsItsConventionWhereTheWaysDiffer() throws {
        func convention(_ role: String) -> SwiftSlotCalls.Convention {
            .init(role: role, origin: "metadata", register: 2, metadataFrom: .init(root: "result"), kept: [])
        }
        func row(_ convention: SwiftSlotCalls.Convention?, _ reason: String? = nil) -> SwiftSlotCalls.Call {
            var row = SwiftSlotCalls.Call(address: 0x100, function: 0x80, form: "blr")
            row.state = "proven"; row.table = "valueWitness"; row.offset = 8
            row.convention = convention; row.conventionReason = reason
            return row
        }
        let one = convention("destroy"), two = convention("initializeWithCopy")
        var old = row(two)
        old.loads = [.init(address: 0x90, also: [0x94], kind: "slot", offset: 8)]
        func joined(_ old: SwiftSlotCalls.Call, _ rows: [SwiftSlotCalls.Call]) throws -> SwiftSlotCalls.Call {
            try XCTUnwrap(SCBuilding.joined(old, rows.enumerated().map { (UInt64($0.offset), [], $0.element) }))
        }
        let same = try joined(old, [row(one), row(one)])
        XCTAssertEqual(same.convention, one)
        let kept = try joined(old, [row(one), row(nil, "typeNotProven")])
        XCTAssertEqual(kept.convention, two)
        XCTAssertNil(kept.conventionReason)
        XCTAssertEqual(kept.ways.map(\.conventionReason), [nil, "typeNotProven"])
        let none = try joined(row(nil), [row(nil, "typeNotProven"), row(nil, "typeNotProven")])
        XCTAssertEqual(none.conventionReason, "typeNotProven")
        let differ = try joined(row(nil), [row(one), row(nil, "typeNotProven")])
        XCTAssertEqual(differ.conventionReason, "waysDiffer")
        XCTAssertNil(differ.convention)
    }

    func testImagesGiveTheCommittedDocuments() throws {
        try XCTSkipUnless(Self.exists("expected"), "There are no expected documents.")
        let names = try Self.files("expected", ".json")
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let expected = try Data(contentsOf: Self.folder.appendingPathComponent("expected/\(name).json"))
            XCTAssertTrue(try Self.document(Self.image(name)) == expected, name)
        }
        guard Self.exists("lines") else { return }
        for name in try Self.files("lines", ".jsonl") {
            let lines = try Data(contentsOf: Self.folder.appendingPathComponent("lines/\(name).jsonl"))
            XCTAssertTrue(try SwiftSlotCallsReader().read(Self.image(name)).lines() == lines, name)
        }
    }

    /// The slot calls read the flow without string literals. In the copy, the function at 0xdb8 forms the object
    /// word of a literal whose text would be the function at 0xfe4. The documents are those of the Python reader,
    /// by digest, without the versions of the two models of the slot calls.
    func testStringLiteralsAreNoUseForTheSlotCalls() throws {
        let original = Array(try Data(contentsOf: Self.folder.deletingLastPathComponent()
            .appendingPathComponent("swift-static-data/images/strings-o.macho")))
        let changed = SwiftTables.changed(original, [.init(offset: 3512, hex: "69100010290141b2c0035fd6")])
        for (bytes, digest) in [(original, "18f8c57731d5737de22bbb3d4f0731d241fbeec7ce28f7cdc92b704dd3501a9b"),
                                (changed, "debae96000be3607d31d3dbe7fbd859aa7ebc7db90f330ff3e6ed192b98c90b8")] {
            let text = String(decoding: try Self.document(bytes), as: UTF8.self)
                .replacingOccurrences(of: "swift-slot-(calls|flow)-v[0-9]+", with: "swift-slot-$1", options: .regularExpression)
            XCTAssertEqual(SHA256.hash(data: Data(text.utf8)).map { String(format: "%02x", $0) }.joined(), digest)
        }
        // The one site of the image does not depend on the uses, so they are looked at, too.
        for literals in [true, false] {
            var resolver = SMReading(try SMImage(changed)).resolver
            var reader = try SDCodeReader(&resolver)
            reader.literalUses = literals
            XCTAssertEqual(try reader.read(&resolver).uses.contains { $0.address == 0xfe4 }, literals)
        }
    }

    /// A generic class with one parameter and nothing behind it: the padding behind the parameter is part of its
    /// record, which no case states.
    func testRecordLengthEndsBehindThePaddingOfTheParameters() throws {
        let name = try XCTUnwrap(Self.files("images", ".macho").first)
        var bytes = try Self.image(name)
        let image = try SMImage(bytes)
        let section = try XCTUnwrap(image.sections.first { $0.name == Array("__text".utf8) && $0.size >= 68 })
        let start = (section.address + 3) & ~3
        let at = try image.offset(start, 64)
        bytes.replaceSubrange(at..<at + 64, with: repeatElement(0, count: 64))
        bytes[at] = 16 | 0x80  // a generic class
        bytes[at + 52] = 1  // the parameter count of the header at 52
        bytes[at + 60] = 0x80
        XCTAssertEqual(try SMImage(bytes).recordEnd(SCExtentRecord.type, start), start + 64)
    }

    func testEveryImageAccounts() throws {
        let names = try Self.files("images", ".macho")
        XCTAssertFalse(names.isEmpty)
        for name in names {
            let bytes = try Self.image(name)
            let document = try SwiftSlotCallsReader().read(bytes)
            XCTAssertEqual(document.counts.sites, document.calls.count, name)
            XCTAssertEqual(document.calls.count, document.counts.state.values.reduce(0, +), name)
            XCTAssertEqual(document.calls.filter { $0.reason != nil }.count,
                           document.counts.reason.values.reduce(0, +), name)
            XCTAssertEqual(document.counts.table.values.reduce(0, +), document.counts.state["proven"] ?? 0, name)
            XCTAssertEqual(document.counts.closed + document.counts.open, document.counts.state["proven"] ?? 0, name)
            XCTAssertEqual(document.calls.map(\.address), try Self.branches(bytes), name)
            XCTAssertEqual(document.lines().split(separator: 10).count, 1 + document.calls.count, name)
            var tally: [String: Int] = [:]
            for call in document.calls {
                tally[[call.state, call.table, call.basis, call.reason ?? call.openReason ?? call.closed.map { _ in "closed" }]
                    .compactMap { $0 }.joined(separator: " "), default: 0] += 1
            }
            print("rows \(name) outside=\(document.counts.outsideFunctions) "
                + tally.sorted { $0.key < $1.key }.map { "\($0.key)=\($0.value)" }.joined(separator: "; "))
        }
    }

    /// The addresses of the indirect branch words of the functions, data left out.
    private static func branches(_ bytes: [UInt8]) throws -> [UInt64] {
        var resolver = SMReading(try SMImage(bytes)).resolver
        let program = try SDCodeReader(&resolver).program()
        var found: [UInt64] = []
        for index in program.starts.indices {
            let body = program.body(index)
            for (position, instruction) in body.instructions.enumerated()
            where !instruction.isData && SCSite.form(instruction.word) != nil {
                found.append(body.address(position))
            }
        }
        return found
    }

    func testDocumentsAndChangedCopiesGiveTheirDigests() throws {
        try XCTSkipUnless(Self.exists("digests.json"), "There are no digests.")
        let digests = try SwiftTables.decoded(Digests.self, Self.folder.appendingPathComponent("digests.json"))
        try SwiftTables.check(images: digests.images, image: Self.image, Self.document)
        if Self.exists("cases.json") {
            try SwiftTables.check(cases: Self.folder.appendingPathComponent("cases.json"), outcomes: digests.cases,
                                  image: Self.image, Self.document)
        }
        try SwiftTables.check(changed: digests.changed, image: Self.image, Self.document)
    }
}
