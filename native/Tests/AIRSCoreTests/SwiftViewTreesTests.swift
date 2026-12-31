import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "6662ebaec33658192aca98df82714625089d58455198fe0b21d1c931c9da5b7a",
        "forms-o": "1e152e1af31ec7358072103d1d4dc9ddc39e34226010cb3b50386060f74dd79e",
        "forms-onone": "072f70dba5d656078f09100f26cb16aab86a2dc20cb9e43b6dbb8f2d2849676f",
        "forms-osize": "15ab792ddd458b353fe82fa134439f8b91a80e7bcf365ff1ac6c11cd84c72346",
        "kept-arm64e": "e882dccb52bf051d57ea4060537398e9352eb7f14f19cc246bddb2e66e97237b",
        "kept-o": "7c6dce0d69838d7ba92de5159e0035df09e1760674d913222ea7d0d77a3196ba",
        "kept-onone": "5d93120c35a843284d56d103b7449b8efb207c113f75aaf3cf79a0fe3a13eadc",
        "kept-osize": "4431a9e63685f4064b4fd2bb2a64d7b69519d5e7be1f93d08450af4c7f07af64",
        "paths-arm64e": "592d499f55c8c060503ee2685f440b7f1195d37231f1bf1e0945512d690dd346",
        "paths-o": "e057b602b71290f0114070e2451dad8a71df0065dd87a8946c46a5958266c4c7",
        "paths-onone": "50995a41f5ed8ca435a25c02ec32df39b37f248d6d0728e5ba8e53fe21a32b74",
        "paths-osize": "fc5dbe4295661da248b74b70437e838edf5e7e35915f80a107e1bb198e6c293d",
        "shelf-arm64e": "51f11832e5b49164eff3d4a25864f1e94b0293172a0da2cd4cbb0e94854f73c3",
        "shelf-o": "bf5b2b7a3fefb1219a99575be56d34e8847b99ce2eec1d51a8dcf867fb44244c",
        "shelf-onone": "fac5b902f7e73b59eadedc332be461123d313a7378f052cb961be5d81451ca0b",
        "shelf-osize": "af796f2f5a2bcab5cbaf6665e18745858e6fcb01e74de580a6941d5f48ff8c32",
        "slots-arm64e": "515c95406da9629100f3fb9a47eeba00ffd3e6df4d32604e32ff364157d1c7f8",
        "slots-o": "541ce7c56af0409c8e1116b9cea213b3e892a10d12e6432cab5b00f0ad4a88a1",
        "slots-onone": "93c66b505cdf743b8034af62ef660b8ea824a21895601524cd4788edc0002ec7",
        "slots-osize": "0e439be81439f533bc2f12b23473c30e7a092e753cd82ad77aacc4348af6d278",
        "stored-arm64e": "d78533317a8d704f84cdb744d99a90242f48cea80501a93444df9582f34fa841",
        "stored-o": "a428a630ee0e0ee81de107bb686baf844600cf4d1d9143083e4f9633f0c8e3bf",
        "stored-onone": "ec305bb72198599455bc30f899159eac3fa152ce9fe476b5011398ef582442e5",
        "stored-osize": "994b190b75c96ac15a6fd5781439d9ca0d56af4c029fafaff46221ca52cefae5",
        "views-arm64e": "a00661e48f417862a98d7a8faffb36a1b3071bf8a7fea5e386a9e8b98db0bef1",
        "views-o": "dbb3d5fdb38a0d64a9c4ef9796ffa8507c8e3fad81b0c1b12f2e019a1545f824",
        "views-onone": "d0446975a47e560132ce1f798aae15dd40640141d319a3bedbb99910c74492dc",
        "views-osize": "f689225b68eb4e2a79f7c0e358e0c525dfe0c2007802236a5b8a6039baffa623",
        "words-arm64e": "495a68dac24e2438fdcff3a3722703ef65287738ec8d31d18a08bacefa7aa78b",
        "words-o": "acedf9d6910bd6699006b53a2b66280e81f4cb2a88275e0fa8dc11b306a1e959",
        "words-onone": "72de37ce543f6dade487bd85edabc47a266d4f252f4311bbb0c043b19f4c02a2",
        "words-osize": "0355b00ad29fdd1d4e4633caf7b9f57ec2ca2998a54d7309646b81fb6e6fd6ff",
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

    /// Two rules that no image shows, by changed bytes of `views-o`; the Python reader gives the same bytes.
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
        for (bytes, digest) in [(apps, "63cc9dd384900989f434480f15f1ece904c6f68f01c8aa76af16a6e4f7e38812"),
                                (unlisted, "4086b25fe5231f41f310030b040ef05521b86ce5fa71f7b39e259948b489fa39")] {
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
        for (bytes, digest) in [(closure, "6c56838190fd8fba39adbef686fcdaadfeb87e01cecc85eb2fe201eff12231fb"),
                                (shared, "abaca4e7ff3d38d6aaaa25afd5e8513f11ea241ad215aebe1fdafa7a668f2578")] {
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
            (views, [(0, "efd08c7b872e15169d059f5469b56a9e409a04e8c692c6c8174faea17f5c2c69"),
                      (1, "efd08c7b872e15169d059f5469b56a9e409a04e8c692c6c8174faea17f5c2c69"),
                      (7, "9f7243d5324c953d24fac79a6e5bbe6ce3b77d0d526c0df42b807c838b78781d"),
                      (74, "225d78d313e571db1552b54fb03f205df37aa459062c118854094c51c0b686af"),
                      (147, "9b52b317f38a43b7c77aa6ff1622b43cfab956ffdff610a5041553146ad3ce0b"),
                      (148, "e821e2532a21c301921672f78f44d7b4950c3f268ed2985a521ac23a15b22943"),
                      (149, "e821e2532a21c301921672f78f44d7b4950c3f268ed2985a521ac23a15b22943"),
                      (161, "e821e2532a21c301921672f78f44d7b4950c3f268ed2985a521ac23a15b22943"),
                      (174, "e821e2532a21c301921672f78f44d7b4950c3f268ed2985a521ac23a15b22943"),
                      (175, "dbb3d5fdb38a0d64a9c4ef9796ffa8507c8e3fad81b0c1b12f2e019a1545f824")]),
            (apps, [(14, "a502494d17df5111b298a0c38e486126e899618caeb1e5eaaf2bf6e5a66cbf01"),
                      (0, "c0056a6f6b52013d511cc5b48ed3b1af9a3084e1e9bfc333cd07b04dcc2ef54d"),
                      (1, "c0056a6f6b52013d511cc5b48ed3b1af9a3084e1e9bfc333cd07b04dcc2ef54d"),
                      (7, "7b987f15f61743c55c8a7578682f2fbd7548258f2593edf49bb3f7bdb72a9c80"),
                      (75, "38da1818aeb513ab9232708ddb651b51b32e838f4ae41c55d0f5c789e8bfb9b9"),
                      (147, "baa537f24d212f4b119e5f5fbbbb927f78a7381b90e9c7ddcbb290dd6a7d087a"),
                      (148, "4ce1adf8f01a97992e23054bd2c8cf25e808d2afc80f6ad13dda69c7c9ff5d32"),
                      (149, "4ce1adf8f01a97992e23054bd2c8cf25e808d2afc80f6ad13dda69c7c9ff5d32"),
                      (150, "bbba75af2ceffd2109a841e5e60c32a8af8934dc219a569071dd4e1fe987c669"),
                      (151, "bbba75af2ceffd2109a841e5e60c32a8af8934dc219a569071dd4e1fe987c669"),
                      (161, "bbba75af2ceffd2109a841e5e60c32a8af8934dc219a569071dd4e1fe987c669"),
                      (172, "bbba75af2ceffd2109a841e5e60c32a8af8934dc219a569071dd4e1fe987c669"),
                      (173, "63cc9dd384900989f434480f15f1ece904c6f68f01c8aa76af16a6e4f7e38812")]),
            (forms, [(0, "bc9cc56895f6729c7a0702b194e159d90de1e14adbe49fbd4139c6e7fe169613"),
                      (1, "bc9cc56895f6729c7a0702b194e159d90de1e14adbe49fbd4139c6e7fe169613"),
                      (7, "6165aa975efbd1f8c2454288d19a7df147598f3419b0237d023d406d1227acc3"),
                      (69, "58739ec764dec3a5d777539321df96e7b55002e10e4cf64ccd9454c146abdb1d"),
                      (138, "01d4d93f4586c028532123934efac2efda318908da5b3646e4f6d985d07551de"),
                      (139, "6732edaad2a5f9d734566f22a0f6f028c8ab7785fcb2815271dba2acb723c077"),
                      (140, "6732edaad2a5f9d734566f22a0f6f028c8ab7785fcb2815271dba2acb723c077"),
                      (161, "6732edaad2a5f9d734566f22a0f6f028c8ab7785fcb2815271dba2acb723c077"),
                      (182, "6732edaad2a5f9d734566f22a0f6f028c8ab7785fcb2815271dba2acb723c077"),
                      (183, "1e152e1af31ec7358072103d1d4dc9ddc39e34226010cb3b50386060f74dd79e")]),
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
