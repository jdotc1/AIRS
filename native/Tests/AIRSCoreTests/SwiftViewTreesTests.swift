import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "97a2019874e6f451da203f709f843d3835b7a0780e4bee0c72fa2639c5a646d9",
        "forms-o": "0c94c082651c91ba6aef6f916ca28ea19045eb4e13b62c10a586de1bd703fd6f",
        "forms-onone": "2902e5a1608c29f58b1c1a2a79b697fbfaba091c25134d58f919e2d40282c0c0",
        "forms-osize": "bd62792d27164d81e8aef4c89029f4ae55affb31c3b59d749c87a9720d4a64c9",
        "kept-arm64e": "3c610976b609bd95e19e58768c646f1092ed1dc200cff1e653f88b2f0f89bc63",
        "kept-o": "5c88e4c767274081234d07bf02c72b782b74209c36a45b717141f789fa5c91ca",
        "kept-onone": "898334cc1483454f25bef385eb1c0892f69ebfab74f8531470207f3b1710e26c",
        "kept-osize": "baeac58107d7cb57b24a24e650b056c9ad198f42a4f5d031982cb077df5791b9",
        "orchard-arm64e": "4a306a71002c6cf72b3d898ae3426cfc695239a549c23aa0ba083c6354cd520d",
        "orchard-o": "7227b01003dfd8062b2996c3c02b178fc5ef5512864487b380265951454bec4a",
        "paths-arm64e": "bbe3a01e9e10eb53a841538a99b416e4052cc31f20f4bd320cb011ce9077b18d",
        "paths-o": "113cbbd44636f7e202f2719b5c4033356c3568dd0efd46671395aeb6865021a0",
        "paths-onone": "088608c3c84e0d99361957f1bb9597db61621afc7b75587918146911e2c992e6",
        "paths-osize": "c1bb370ab9e60d472187ad7c80e5c985c3c744b7c57a8522e92dbfb17c7ad1c5",
        "shelf-arm64e": "d106f0867318a8a00ac4b6d4129bdb4a258e8ca731b44918d5d47e1d3efeb99b",
        "shelf-o": "722dc68625677faca18ad0723a45fb8813cde2fded7d9d69202bb817dca7c37d",
        "shelf-onone": "5a1f3127c9f453daec9e140ed17569516d0f399bd176c97b4f122909f496224e",
        "shelf-osize": "9fbbfd41ed595234def03d16a5201e667da3f46e31ae87146f6ffd7503c0d79d",
        "slots-arm64e": "57a35cc4867def1799442345143d0ee04fbe385175b573e6523b3e9a83a6fbd0",
        "slots-o": "bb265b83bf2f2e8445cbfe790eb8c2d01d7a423afdff4d3769cb4a4c1544cb6a",
        "slots-onone": "91699d44820c6e7bac44390cc5734027f161b5212d0de0d94dc1d3d2a8d198bd",
        "slots-osize": "71206966ce54138ee6877189d09cd0c0f1c16bdd720bfde92eb8fa0b066a7f8e",
        "stored-arm64e": "655c6a81fa4a4fe18c34792716f15458e5e46678994751badab0eb2341eefe5c",
        "stored-o": "7ff812e4c5c23f4b8176a0153552efaa31b34643b782d5c1c660ab4c10fe857e",
        "stored-onone": "4ca40489d077fb834b7486a4a4c7cfd671b6c0a85f2f5494dfcdc88c2258dcdc",
        "stored-osize": "3f054bdd4423a0873542697f46173699a1b9d2ecef9d85aa017b6b2583888bf9",
        "views-arm64e": "a66931157a6907f0975c301500605896fa37b0ae9ffd95d54d63af215493df9f",
        "views-o": "b3016a62d1737a63bdaffd58a3d44a83f9b8797eb26f64686ea57de4ac1cac34",
        "views-onone": "eac0a43a9d778a90915c7bd3bbfc0de61b8f9c7017729d0c14944a878f907b95",
        "views-osize": "edbb2939777e2820297c279bf838e0f6421fe6818f1cb7d60d6f47655470bfe1",
        "words-arm64e": "967ca238f6c744e7606bb9f7054a44d5986438e085eeff3e6c3596f45dea599c",
        "words-o": "bf1d463e2f87684e6c82276531d79d78096e09883861f790be3393c9b2d3d03d",
        "words-onone": "e812e4d5809450ff96c1a20edfa79b7bb0fb3a29f344c2a9eeb20332ec0625b9",
        "words-osize": "a409b747e8a9e9754d7e9549db356902356f2042bbac4e497476ed9fc4a68b7f",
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
        for (bytes, digest) in [(apps, "7ba572584c960253b74d3c25af16db49b667a8f0d1927373e3349664cc85e94a"),
                                (unlisted, "b421a12fa74665ead70a41173bdc7c7ee87435ba7c58bd86631cddfd503d7ec4"),
                                (kept, "b705cdb5fffea037b85ed1c12e8fc7117d426c91b447d6549908044089dcab84")] {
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
        for (bytes, digest) in [(closure, "60fc28b759db98ca15b5d14772d56e15e1a64759291d1180edb5a765a9f32f01"),
                                (shared, "0c9195b84b7a6039162b75a4c61390383863cde571d0223cbdceafc48daeba45")] {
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
            (views, [(0, "e27f240f6800d7ff0c7090fe543764546c5f4c254b03cf3a70317882eb52794d"),
                      (1, "e27f240f6800d7ff0c7090fe543764546c5f4c254b03cf3a70317882eb52794d"),
                      (7, "92e22fbb3f2f8661613cc3cf3b7fbd4f5aa9c4cacf8c97a1b89c03f9e786322e"),
                      (74, "d31eb3cc4df1dbd03b271d37e4a9a93b42711723518cc9a5ece90504699f0582"),
                      (147, "dcafc41bb5c84a095b3d80f20ed265abbae6b4d8157cb71dc9d1e93cd63b1086"),
                      (148, "1b379040a42b317faea3152dec3dfe4c9b999ff19f982abe8ec20135026165f5"),
                      (149, "1b379040a42b317faea3152dec3dfe4c9b999ff19f982abe8ec20135026165f5"),
                      (161, "1b379040a42b317faea3152dec3dfe4c9b999ff19f982abe8ec20135026165f5"),
                      (174, "1b379040a42b317faea3152dec3dfe4c9b999ff19f982abe8ec20135026165f5"),
                      (175, "b3016a62d1737a63bdaffd58a3d44a83f9b8797eb26f64686ea57de4ac1cac34")]),
            (apps, [(14, "eb3d77ba8adf3df65f40ec06fe7fb2a423fd03fe37ee1b717d45b49e90a1a7d6"),
                      (0, "8f713d7711e13a9fa881bb6c022e1c8c6ae28de19f4f6433838566927d5b4576"),
                      (1, "8f713d7711e13a9fa881bb6c022e1c8c6ae28de19f4f6433838566927d5b4576"),
                      (7, "d44214ae34c12171f52df89fec58b49763834fea0e98fa5a7f8379b250949a2e"),
                      (75, "e5f0560833cf87fe02ea49ada2a652d1f926f85ee43953a08ecdd9d160375e6b"),
                      (147, "128de4c10821dc68ff7a512cc982d2cf4e118c78f12efaa7116ee15a4d84b1a4"),
                      (148, "7d59de42726253c17ef6bdf09ff14cd3bf42b841a5dd4e1997a79c12fa8686a5"),
                      (149, "7d59de42726253c17ef6bdf09ff14cd3bf42b841a5dd4e1997a79c12fa8686a5"),
                      (150, "9e48b5b04553f5af2ce205122da5c3320eaece466f56a204a19645260f838f43"),
                      (151, "9e48b5b04553f5af2ce205122da5c3320eaece466f56a204a19645260f838f43"),
                      (161, "9e48b5b04553f5af2ce205122da5c3320eaece466f56a204a19645260f838f43"),
                      (172, "9e48b5b04553f5af2ce205122da5c3320eaece466f56a204a19645260f838f43"),
                      (173, "7ba572584c960253b74d3c25af16db49b667a8f0d1927373e3349664cc85e94a")]),
            (forms, [(0, "1ee6529a49128c5fae402d449105b9eb8165ac8a0370846b722249931618fa5f"),
                      (1, "1ee6529a49128c5fae402d449105b9eb8165ac8a0370846b722249931618fa5f"),
                      (7, "4fcf08df479ed005e480c9c189033b0db46a7bdf7c50cc23749a89d99704c1b9"),
                      (69, "1994f37714be56044f480349444beab6a498f63fa121254125ebbe1915b6af33"),
                      (138, "1e25b5322f2cb70e942bf0223d0f4978cccabbbd3768e28415f7003ef2d8bb4f"),
                      (139, "03ba752931f36e000e753a438cb762272fe29577fd5596cc29b98256d8817969"),
                      (140, "03ba752931f36e000e753a438cb762272fe29577fd5596cc29b98256d8817969"),
                      (161, "03ba752931f36e000e753a438cb762272fe29577fd5596cc29b98256d8817969"),
                      (182, "03ba752931f36e000e753a438cb762272fe29577fd5596cc29b98256d8817969"),
                      (183, "0c94c082651c91ba6aef6f916ca28ea19045eb4e13b62c10a586de1bd703fd6f")]),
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
