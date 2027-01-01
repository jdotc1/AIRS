import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "b2dce5f9e53253c4df19354dd9aa4c9116487fde77b486f5d75680cd45257eec",
        "forms-o": "6060c41cf5e4b0d30b8edcf511ab4b027e8c1c98bab62bc6c2b868818b4e393a",
        "forms-onone": "eb1b0843c8545f70452c41341f7c36f2821603a385832422ff104f9619bd632b",
        "forms-osize": "3849f5da64417eb57ef5b9022357dd031913d21369817e527c73b8b53921d27f",
        "kept-arm64e": "8995093be8a1a551fb6bb2e6d0338048e2cdec93e7dd1baa839f5c3ee9d85291",
        "kept-o": "84355734777bdfe850549b9b6c5ac2b61d2f738312635d20686465e94c7ea792",
        "kept-onone": "84319d16118ccd62ad9271a926e40546b2bf5159433295600e2ed188c2237b61",
        "kept-osize": "6a1849bfad42b06d0e4adf9de5af65ace60bfef043354354916a40d1a290da3e",
        "orchard-arm64e": "8f2db69aa00e2986220f3a230afaa06ce3ea10c0f9d281ca5e69685c4c75f397",
        "orchard-o": "9fd6895642b33ab52e1e27a8650669cea225571403193faf32ce4c2f484de82c",
        "paths-arm64e": "e74e6dc7c6bf935ba382d59b25858713525e749d828bab06e44ec533e416d2ac",
        "paths-o": "60ee7799c3ea73453007ccf7a88b96d2297358b72908e148445096efd04327a5",
        "paths-onone": "1d6720f1631f2c4be6b437318f3c276feaa04c5a5ca4dd4db0bea16542c61067",
        "paths-osize": "632eba468b1ecf6c5d9630127f24835c72eccc9befd3272b435159d7aa637d7e",
        "shelf-arm64e": "c22a0ede1266dc952faa0f901743e88232ce2b71ee8c75e4c5b06b12817b970f",
        "shelf-o": "0ac46f4f42a74118ac382e8b89e7ebd823d7feaae7d068b6e5e1efbd2ba47d40",
        "shelf-onone": "048e622591c588357fe70371b6c2b848cccef248b486944f8c138acac81fd6ff",
        "shelf-osize": "da88176ecd22b01d32b790fe3a44a2e620a937afbdfdb15720bb0bbe42d0de52",
        "slots-arm64e": "c80951412eaf80f8494299129ea35ad4dc751f3186a1903665ef5d5455567fa7",
        "slots-o": "d872554fa4c63267a5862585b417d61f5da57066ebd36d1469462db0b6b84bc1",
        "slots-onone": "63b3b89466bff048b519c7c9b0b3689a521d39d44476e251ec6311833842b4f3",
        "slots-osize": "df2bd6412cc09093af57ee716e8275d3e6b17f1e92962db94a5ae666e7f4b023",
        "stored-arm64e": "9a9b6cc76203109e689f5796ce30cc5dcee4f9080a64cbf5c334b4f269e6c28d",
        "stored-o": "243ec7b80af6a0d03b45a640541e94ca17512621e83c4e4c38ed87a04e0088f6",
        "stored-onone": "bb42aac8f0ecd58560938dd25d0e328b45eac6dd96091e35cc1da77ca43dfd67",
        "stored-osize": "77cd034c0bea49298ec9a3f0aeff935123c2a2bc9d49834d1ca98d9cdb80cbbe",
        "views-arm64e": "cf416b3b3e42b9cdf87d0e18c672c1c673e6f6309ba1b2e7c0bc2a1e8ae4c039",
        "views-o": "f0c2be93fbae7b735e87ddcb0b53d38d2977cea36748d53fad9837cfead713f1",
        "views-onone": "fb0e384a62ef9be0b20bac07affa0175147dd66da42f5ff67b9a040f113948d0",
        "views-osize": "fa6c4446c402b11e695cb262f11cca9b58bc46f863c434f5aaae451c77c92d4b",
        "words-arm64e": "355b85a573b201b6073d28a0a00de5e957fa3de6b63e9ae52e9afe35a74121df",
        "words-o": "cf54e5cb4d2ba5688e7ba2cb980dcde50ca171dfbcc67895071293283c4af291",
        "words-onone": "26f0403ffcd09636875530aa4c7e396ac9b0fdfd8f0e1c9265e750877e820b8f",
        "words-osize": "611cb17706698430e83ce8393a23de34f2abd0f8eb079394ed0f4fc883acdffb",
    ]

    private static let folder = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-view-trees")

    private static func image(_ name: String) throws -> [UInt8] {
        Array(try Data(contentsOf: folder.appendingPathComponent("images/\(name).macho")))
    }

    @Sendable private static func document(_ bytes: [UInt8]) throws -> Data {
        try SwiftViewTreesReader().read(bytes).canonicalData()
    }

    func testImagesGiveTheirDigests() throws {
        try SwiftTables.check(images: Self.digests, image: Self.image, Self.document)
    }

    /// Three rules that no image shows, by changed bytes of `views-o` and `stored-o`; the Python reader gives the
    /// same bytes.
    func testChangedCopiesGiveTheirDigests() throws {
        // A second type conforms to `App`: the associated type record of a view names the app's protocol.
        var apps = try Self.image("views-o")
        apps.replaceSubrange(0x50cc..<0x50d0, with: [0x90, 0xfa, 0xff, 0xff])
        // An initializer of `Button` that the table does not list: one byte of an imported name.
        var unlisted = try Self.image("views-o")
        let name = Array("ButtonV6action5label".utf8)
        var changed = 0
        for at in 0...(unlisted.count - name.count) where unlisted[at..<(at + name.count)].elementsEqual(name) {
            unlisted[at + 13] = UInt8(ascii: "N")
            changed += 1
        }
        XCTAssertEqual(changed, 2)
        // LDRAA x10, [x12] in a called function, over which the caller holds the address of a box. Version 2 stated
        // the box 0x10000c2c8 of that action, its one capture of the type Stored.Row and the forwarder 0x1000065b8.
        var kept = try Self.image("stored-o")
        kept.replaceSubrange(16908..<16912, with: [0x8a, 0x05, 0x20, 0xf8])
        for (bytes, digest) in [(apps, "288d6b4a893459c2b36e75f6078773498ea70323464724d81c6d7339b9f8429d"),
                                (unlisted, "a01d65e1dbdd8907293bd3ec6f013d83f325e049524683ae72781de15e47ff8f"),
                                (kept, "e4435772af36ccad4ca58be44f6ff9ba3d9ece4db69267c041610988ae863f7b")] {
            let document = try Self.document(bytes)
            XCTAssertEqual(SHA256.hash(data: document).map { String(format: "%02x", $0) }.joined(), digest)
        }
    }

    /// The code of a scene's content is searched, and a root states the descriptor of its own record even
    /// when another type has its name. Changed bytes again; the Python reader gives the same documents.
    func testClosureCodeAndSharedRootNames() throws {
        // The closure given to the first `WindowGroup` of `forms-o` is a function that has a literal.
        var closure = try Self.image("forms-o")
        closure.replaceSubrange(0x2070..<0x2078, with: [0xe6, 0xff, 0xff, 0xf0, 0xc6, 0x60, 0x3d, 0x91])
        // Two types of `views-o` with one name: the descriptor of `Child` names the string of `Uses`.
        var shared = try Self.image("views-o")
        shared.replaceSubrange(0x4928..<0x492c, with: [0x30, 0xfa, 0xff, 0xff])
        for (bytes, digest) in [(closure, "8324f257ba228477141a844e7f219201ad18123c6c429121449fc6a3ca6681b0"),
                                (shared, "3fa47cec69828f33122fa474c37c783a06b5a21b09e5487f78873154a59fdec3")] {
            let document = try Self.document(bytes)
            XCTAssertEqual(SHA256.hash(data: document).map { String(format: "%02x", $0) }.joined(), digest)
        }
    }

    /// §7 with a smaller limit on the rows; the digests are those of the Python reader with the same limit.
    func testRowLimitsGiveTheirDigests() throws {
        let views = try Self.image("views-o")
        var apps = views
        apps.replaceSubrange(0x50cc..<0x50d0, with: [0x90, 0xfa, 0xff, 0xff])
        let forms = try Self.image("forms-o")
        let cases: [(bytes: [UInt8], digests: [(Int, String)])] = [
            (views, [(0, "50cf03454a8a869986d5165ca0f1e9c705b412443da78f92b6091de1cfb14b41"),
                      (1, "50cf03454a8a869986d5165ca0f1e9c705b412443da78f92b6091de1cfb14b41"),
                      (7, "0056ea130388242a775746cb4edf052eb6e45f6ff476b94ef9a13e4c63968ac3"),
                      (74, "8cf39363f7c85979951541c80c1719b313e258f55ba46571fb9f19ae65aad7b9"),
                      (147, "854a44a4768f39698af5244e2df85a2b41f7ef974b9b0ec7cc0bb87a239f595f"),
                      (148, "66443d989c2492cfdc1c4e62cdea8945c555c9a14032f40c92c018e5a632d286"),
                      (149, "66443d989c2492cfdc1c4e62cdea8945c555c9a14032f40c92c018e5a632d286"),
                      (161, "66443d989c2492cfdc1c4e62cdea8945c555c9a14032f40c92c018e5a632d286"),
                      (174, "66443d989c2492cfdc1c4e62cdea8945c555c9a14032f40c92c018e5a632d286"),
                      (175, "f0c2be93fbae7b735e87ddcb0b53d38d2977cea36748d53fad9837cfead713f1")]),
            (apps, [(14, "db9e8af6ad46d9a14b7f90a3e0459db21188b9fc8747cedf6c35877e3a52c5ae"),
                      (0, "d5d3075c25609f06ae89710d4e634b662cfeda5d3be88acd33f17fe77f16fee1"),
                      (1, "d5d3075c25609f06ae89710d4e634b662cfeda5d3be88acd33f17fe77f16fee1"),
                      (7, "c4d762e106b41ea21bf9a4b55fe1d210e656645a5f276a5497fad079a8198a11"),
                      (75, "a6c636bad0c59a598d39f337330b31186c4dcbe82ffc6a34c0570d97ed511e0a"),
                      (147, "7d2301e38e7ab44ce4a04210f2abb4a6e86ffc38aa8e718ed15e2173e1b006d2"),
                      (148, "d6aac38385bcd5804db90baf59bfc5530f2f9cfc207ca6a8f7f4e08a7017d08c"),
                      (149, "d6aac38385bcd5804db90baf59bfc5530f2f9cfc207ca6a8f7f4e08a7017d08c"),
                      (150, "5d631c128227a38764ccb74e698eaf80dbe9b013035de8f75b2033f946f87c20"),
                      (151, "5d631c128227a38764ccb74e698eaf80dbe9b013035de8f75b2033f946f87c20"),
                      (161, "5d631c128227a38764ccb74e698eaf80dbe9b013035de8f75b2033f946f87c20"),
                      (172, "5d631c128227a38764ccb74e698eaf80dbe9b013035de8f75b2033f946f87c20"),
                      (173, "288d6b4a893459c2b36e75f6078773498ea70323464724d81c6d7339b9f8429d")]),
            (forms, [(0, "7af5e013fbb98b3baf88450c4789f18da6f294986ea4ead2aa70b209a10152f9"),
                      (1, "7af5e013fbb98b3baf88450c4789f18da6f294986ea4ead2aa70b209a10152f9"),
                      (7, "780a6bd9d1edc16d7a932750c2732b7a978780a68359bf10f7f0b141d40abb0e"),
                      (69, "76fa06daff6b8f0e965483183cb03de016654101a19aadde6c63a8e681fb8344"),
                      (138, "d1a13265277d8539165ac5c11b75bd7309debdc3bed70f858a63d1ed19681168"),
                      (139, "22f93cd2013afd98796dd8b572a9efa15060fa9291edd6936c59795099f737ab"),
                      (140, "22f93cd2013afd98796dd8b572a9efa15060fa9291edd6936c59795099f737ab"),
                      (161, "22f93cd2013afd98796dd8b572a9efa15060fa9291edd6936c59795099f737ab"),
                      (182, "22f93cd2013afd98796dd8b572a9efa15060fa9291edd6936c59795099f737ab"),
                      (183, "6060c41cf5e4b0d30b8edcf511ab4b027e8c1c98bab62bc6c2b868818b4e393a")]),
        ]
        for (bytes, digests) in cases {
            for (limit, digest) in digests {
                var reader = SwiftViewTreesReader()
                reader.rowLimit = limit
                let document = try reader.read(bytes).canonicalData()
                XCTAssertEqual(SHA256.hash(data: document).map { String(format: "%02x", $0) }.joined(), digest,
                               "limit \(limit)")
            }
        }
    }

    /// §7: what stops the reading of the code declines its rows as a whole; the rows of the types stay.
    func testWorkThatRunsOutInTheCodeLeavesTheTypeRows() throws {
        let views = try Self.image("views-o")
        let whole = try SwiftViewTreesReader().read(views)
        var reader = SwiftViewTreesReader()
        reader.codeWork = 1_000
        let short = try reader.read(views)
        let types = try XCTUnwrap(whole.rows.firstIndex { ["action", "closure", "literal"].contains($0.kind) })
        XCTAssertEqual(short.rows.map(\.kind), whole.rows.prefix(types).map(\.kind))
        XCTAssertEqual(short.declined.map(\.reason), ["code:workLimit"])
        XCTAssertNil(short.declined.first?.record)
    }

    /// Made instructions at 0x1000, with functions that do nothing at 0x2000 and 0x3000. Nothing runs.
    private static func made(_ words: [UInt32]) -> SDProgram {
        SDProgram(starts: [0x1000, 0x2000, 0x3000], body: { index in
            let code: [UInt32] = index == 0 ? words : [0xd65f_03c0]
            return SDBody(start: UInt64(index + 1) * 0x1000, count: code.count, word: { code[$0] },
                          isData: { _ in false })
        }, stubs: [:])
    }

    /// `BL` or `B` from word `position` of the function at 0x1000.
    private static func jump(_ opcode: UInt32, _ position: Int, to target: Int) -> UInt32 {
        opcode | UInt32((target - 0x1000 - position * 4) / 4)
    }

    /// §8.5 and §8.6: only a 64-bit move, store and load carry a part of a result.
    /// A function of more than 16 words that holds a refused word, called between a key and the initializer that
    /// takes it, keeps none of x19 to x28. Changed bytes of `stored-o`; the Python reader gives the same document.
    func testARefusedWordInACalledFunctionEndsWhatItKeeps() throws {
        func titled(_ bytes: [UInt8]) throws -> Bool {
            try SwiftViewTreesReader().read(bytes).rows.contains {
                $0.kind == "literal" && $0.role == "title" && $0.evidence.first == "call:0x1000011c0"
            }
        }
        var bytes = try Self.image("stored-o")
        XCTAssertTrue(try titled(bytes))
        // LDRAA in the function at 0x4164, which the flow does not go through.
        bytes.replaceSubrange(0x4180..<0x4184, with: [0x8a, 0x05, 0x20, 0xf8])
        XCTAssertFalse(try titled(bytes))
    }

    func testThirtyTwoBitWordsCarryNoPartOfAResult() throws {
        let image = try SMImage(try Self.image("views-o"))
        // Any zero byte of `__TEXT` ends an empty string.
        let zero = try XCTUnwrap(image.sections.lazy
            .filter { $0.segmentName == Array("__TEXT".utf8) && $0.size > 1 }
            .flatMap { section in (section.address..<(section.address + section.size - 1)).lazy }
            .first { (try? image.offset($0, 1)).map { image.bytes[$0] == 0 } ?? false })
        // MOVZ and two MOVK of x0 with the address of a zero byte; MOVZ x1, #0.
        let empty: [UInt32] = [0xd280_0000 | UInt32(zero & 0xffff) << 5, 0xf2a0_0000 | UInt32(zero >> 16 & 0xffff) << 5,
                               0xf2c0_0000 | UInt32(zero >> 32 & 0xffff) << 5, 0xd280_0001]
        func calls(_ words: [UInt32]) throws -> [SwiftViewTreeLiterals.Call] {
            var literals = SwiftViewTreeLiterals(program: Self.made(words), image: image, symbols: [
                0x2000: "$sSS21_builtinStringLiteral17utf8CodeUnitCount7isASCIISSBp_BwBi1_tcfC",
                0x3000: SwiftViewTreeLiterals.key,
            ])
            var work = SMWork()
            return try literals.calls(0x1000, wanted: [SwiftViewTreeLiterals.key: [0]], &work)
        }
        // The string of the initializer, the words between, and the call that is given the registers.
        func given(_ between: [UInt32]) throws -> String? {
            var words = empty
            words.append(Self.jump(0x9400_0000, words.count, to: 0x2000))
            words += between
            words.append(Self.jump(0x9400_0000, words.count, to: 0x3000))
            words.append(0xd65f_03c0)
            return try calls(words).last?.strings[0]?.value
        }
        XCTAssertEqual(try given([]), "")
        XCTAssertEqual(try given([0xaa01_03e8, 0xaa08_03e1]), "", "MOV x8, x1; MOV x1, x8")
        XCTAssertNil(try given([0x2a01_03e1]), "MOV w1, w1")
        XCTAssertNil(try given([0x2a00_03e0]), "MOV w0, w0")
        XCTAssertNil(try given([0xaa01_03e8, 0x2a08_03e1]), "MOV x8, x1; MOV w1, w8")
        XCTAssertEqual(try given([0xa900_07e0, 0xa940_07e0]), "", "STP x0, x1, [sp]; LDP x0, x1, [sp]")
        XCTAssertNil(try given([0xa900_07e0, 0xb900_03e8, 0xa940_07e0]), "STR w8 over a stored half")
        XCTAssertNil(try given([0xa900_07e0, 0x2900_27e8, 0xa940_07e0]), "STP w8, w9 over a stored half")

        // The key that a call of the constructor gives to the next call.
        func tied(_ between: [UInt32]) throws -> Bool {
            var words = empty
            words.append(Self.jump(0x9400_0000, words.count, to: 0x3000))
            words += between
            words.append(Self.jump(0x9400_0000, words.count, to: 0x3000))
            words.append(0xd65f_03c0)
            return try calls(words).last?.keyCall != nil
        }
        XCTAssertTrue(try tied([0x1200_0042]), "AND w2, w2, #1")
        XCTAssertTrue(try tied([0xaa00_03e8, 0xaa08_03e0]), "MOV x8, x0; MOV x0, x8")
        XCTAssertFalse(try tied([0x9240_0042]), "AND x2, x2, #1")
        XCTAssertFalse(try tied([0x2a00_03e0]), "MOV w0, w0")
    }

    /// §8.3: a forwarder loads and moves 64 bits only.
    func testAForwarderWithAThirtyTwoBitWordStatesNoTarget() {
        func target(_ word: UInt32) -> UInt64? {
            SwiftViewTreeCode.branch(0x1000, Self.made([word, Self.jump(0x1400_0000, 1, to: 0x2000)]))
        }
        XCTAssertEqual(target(0xf940_0a80), 0x2000, "LDR x0, [x20, #16]")
        XCTAssertEqual(target(0xa941_0680), 0x2000, "LDP x0, x1, [x20, #16]")
        XCTAssertEqual(target(0xaa00_03e1), 0x2000, "MOV x1, x0")
        XCTAssertNil(target(0xb940_1280), "LDR w0, [x20, #16]")
        XCTAssertNil(target(0x2942_0680), "LDP w0, w1, [x20, #16]")
        XCTAssertNil(target(0x2a00_03e1), "MOV w1, w0")
    }

    /// §8.5: a word that more than 64 instructions form is not known. Made instructions, nothing runs.
    func testAWordOfMoreThan64InstructionsIsNotKnown() throws {
        let image = try SMImage(try Self.image("views-o"))
        for (added, expected) in [(63, ["a"]), (64, [])] {
            // MOVZ x0, #0x61; ADD x0, x0, #0 as often as said; MOVZ x1, #0xe100, LSL #48; BL; RET.
            var words: [UInt32] = [0xd280_0c20] + [UInt32](repeating: 0x9100_0000, count: added) + [0xd2fc_2001]
            words += [0x9400_0000 | UInt32((0x1000 - words.count * 4) / 4), 0xd65f_03c0]
            let made = words
            let program = SDProgram(starts: [0x1000], body: { _ in
                SDBody(start: 0x1000, count: made.count, word: { made[$0] }, isData: { _ in false })
            }, stubs: [:])
            var literals = SwiftViewTreeLiterals(program: program, image: image, symbols: [0x2000: "called"])
            var work = SMWork()
            let calls = try literals.calls(0x1000, wanted: ["called": [0]], &work)
            XCTAssertEqual(calls.compactMap { $0.strings[0]?.value }, expected, "\(added) additions")
            XCTAssertEqual(calls.count, 1)
        }
    }
}
