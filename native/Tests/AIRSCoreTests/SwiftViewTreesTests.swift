import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "66263c4ce34bb3351c5c91b1d7f5b8776c6a6dd79ab39d121bab795feacd71a1",
        "forms-o": "d11c90b4701af7f2766ae1e1e6504405aa829575faf9895af8804b88a03a798a",
        "forms-onone": "8bfe82bb24af469ad3760dd23be75b1dae2025bfdad75695298dfe10f7360ffb",
        "forms-osize": "5b8ab3df90a0ed51725cbc9e1eafacee0dfd486bb0d1a5efc3a45ad359f770ac",
        "kept-arm64e": "1cac36c4c1a6fafc8336436f3d908e38c61066dfadb5d2c71bfb5d6b130ae052",
        "kept-o": "e2d303700efd36cece3185e88657eeedb1a6fb9df2dd5315b80effad5009deb6",
        "kept-onone": "b6cf16cbe8274857ab0f034a3cb1a9526195ba3108c5626f9aa399e5c4fcea7b",
        "kept-osize": "d2f0e4a18d532588f5b1e336cafb71ec8581ac9380d6a7151460b1f3b7f355f6",
        "paths-arm64e": "4b1e0e0bc89c9407ccd2fa1f98770d38632ef010319633910911f26e71fe457b",
        "paths-o": "ef889a7dde5be8bc051024f4b50b64bdc7b996aa3575c7f5bb1ad1e73af7215e",
        "paths-onone": "7024cea02c0fb0f336457f77075ffca085399d7aa565d76508b3dff8050c798e",
        "paths-osize": "de9667afa4489616b5385da2f707ef3fd2cd2ed638b341802eb98fbfa7ab688e",
        "shelf-arm64e": "eb1ca557e455b0393a9720f52d7cb42ab9b5a1a76a433fa902fcb6a406a1f49a",
        "shelf-o": "14d4d9c9f36c1794b85ea374a0cf915a2f0b8854cf714cae987ba456825af5e3",
        "shelf-onone": "25b3e9611e7baef5715f27f6f83a850e32757a3ea0b9df2254c510e4901cc46b",
        "shelf-osize": "4933850ff82ec24880de4610cc9f6a820e969c5e11a9e2498f630e6903b4b1ce",
        "slots-arm64e": "3198798b4d5260210e6c9eaca87a989ece2198945f6c9e7975655ebc381da82b",
        "slots-o": "ebd3b5a2b2efa21e3174759ef581223f5b80deb98973129e32e6b3d3ef4bcf30",
        "slots-onone": "211b2e4959d39d44b480d1bdd5297a33c9ef7da51ab9bf14a87c563dc04e2953",
        "slots-osize": "778e26d1eb32f76d2a430d4a5e70ed53a087636d83626adf939fba9f73d9dd01",
        "stored-arm64e": "d5f661d66c5e03b2aaf7e48a7626aa702975d87e491979063e0b9b5e914a1b6e",
        "stored-o": "5b1e9b5c603255ae026823170ba9978d657f96866cfb52a0de9c8fbee243aed8",
        "stored-onone": "de035477185408889f9e8e36658243271f6fd7457d0c342a371f4fb712ea76da",
        "stored-osize": "25e107e766288b3b05843644c00b2cf3d0a669943d91135eda8053cf48068819",
        "views-arm64e": "de7e1ea5302f9b14bf2751c4b4e518933f062b991dcffa9c82a810cf83ecfbdf",
        "views-o": "8d0fcd126fb7eaf6b52574d7e17233692b60469c09e2e39b455a08a9335ec72b",
        "views-onone": "cbbd03d75dc69e45aecd6726451d48b55e027d28566c815407bdd1cf7ebc4a8d",
        "views-osize": "3beb5f8f3265258f16a133fe1efd5c0b1c1548a8b17d5fd8018d5c7c8df71e02",
        "words-arm64e": "6d3f460d19195c33a7b05c09c7d3ef759ce1b57d7d4782d4c11adf6821028e22",
        "words-o": "2a802f731c5e97ea580f0b89cb0aeb8974b27c46a63d5fb00a045ccd4f056f0f",
        "words-onone": "58f3d950b18a4abe6b2a58d0275d01ace50b7905744d4c38c7b600a91e30750a",
        "words-osize": "87c035093c3435af0f238a224e1bac8c851d07506bb7ec2b43913127d737e461",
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
        for (bytes, digest) in [(apps, "a0a07112f74ab645771fa403738a726a5b915357b5aaec9d5a38be94bb134af4"),
                                (unlisted, "7003eab93eb818c20779f76d7663c1b2e2d13b16f6049f9aededc9671a0818d0"),
                                (kept, "0ed23f46b020684a860d11592d6d80aba498e6c5ff735d7adc6ee00930db2097")] {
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
        for (bytes, digest) in [(closure, "a1166011f31f1d6646f16eb02bef1588bc1da5845f37ee16fb1a9c0fae1ece9a"),
                                (shared, "58104e5a0d738e24863b24a018b9ce65e8060748aa677e544ddbf68a6dc90387")] {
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
            (views, [(0, "c79b5dd9702d0b94c3a89039c3cb65b55583ae7654dd8867be0ac169bdf3dff1"),
                      (1, "c79b5dd9702d0b94c3a89039c3cb65b55583ae7654dd8867be0ac169bdf3dff1"),
                      (7, "bb83d99d0ace4acfc4aa6d702fa53e80bd258adea1db4e12eb3529ebe3c74bd1"),
                      (74, "5a9b60779a42258937814e015be48f4c28e0e8ae99d89b3cef829d499f97b7c6"),
                      (147, "38a863cb832295132e94eb6d724e01d1687a24634aac36a2b7a0fc9fe89635ba"),
                      (148, "d26b865a473f36404c40fa7da993b45ac0e725ece764b73bd98b7f8138d3570a"),
                      (149, "d26b865a473f36404c40fa7da993b45ac0e725ece764b73bd98b7f8138d3570a"),
                      (161, "d26b865a473f36404c40fa7da993b45ac0e725ece764b73bd98b7f8138d3570a"),
                      (174, "d26b865a473f36404c40fa7da993b45ac0e725ece764b73bd98b7f8138d3570a"),
                      (175, "8d0fcd126fb7eaf6b52574d7e17233692b60469c09e2e39b455a08a9335ec72b")]),
            (apps, [(14, "237c146eab70645f82014242d5676ce4dba4fc9537c995b44ef766809afedfbb"),
                      (0, "168ea8eafc32cf433211c3c5a9db944a30abd255e6bf54ea977ea1aeb215932f"),
                      (1, "168ea8eafc32cf433211c3c5a9db944a30abd255e6bf54ea977ea1aeb215932f"),
                      (7, "fde09d50172faeedad38199b990159375d5fd6e0faa9728d45dcdb9dc497318c"),
                      (75, "891665b02dabba323446984629df1cd5de68d8e02e89aebb6ef8d2d328291b45"),
                      (147, "a9280c8ab72a8eaddab147a286218ab0b066a4cf91dda08c66ed9071bef3da9c"),
                      (148, "b3ba260081d1abe9214fa18cf6143896b803437a1b850925d7eb48b3ef459d71"),
                      (149, "b3ba260081d1abe9214fa18cf6143896b803437a1b850925d7eb48b3ef459d71"),
                      (150, "7ffdff0b9dd8ddb684beb2e8031d90777ffc36b9364fa2566a11b1bb36d3a402"),
                      (151, "7ffdff0b9dd8ddb684beb2e8031d90777ffc36b9364fa2566a11b1bb36d3a402"),
                      (161, "7ffdff0b9dd8ddb684beb2e8031d90777ffc36b9364fa2566a11b1bb36d3a402"),
                      (172, "7ffdff0b9dd8ddb684beb2e8031d90777ffc36b9364fa2566a11b1bb36d3a402"),
                      (173, "a0a07112f74ab645771fa403738a726a5b915357b5aaec9d5a38be94bb134af4")]),
            (forms, [(0, "bb6524d222b008d54ceaca21d8132dbdf9e19623f84f3bfb9df07835ff4d1069"),
                      (1, "bb6524d222b008d54ceaca21d8132dbdf9e19623f84f3bfb9df07835ff4d1069"),
                      (7, "ac32023d346e30faee3683443a743b38cba908aea362b0ae2c56dde94397c2a4"),
                      (69, "517f7e1b1765a29fd92f3ad7a23d01389af294d8c29514b10ca04346edc85329"),
                      (138, "7926a983af1c500adf4317c052b0f43c66aaeeb21e878328efa386c4db15f852"),
                      (139, "07adc538a36f50258a268962c0d627a69cba9b342103cf6a557268387e944d95"),
                      (140, "07adc538a36f50258a268962c0d627a69cba9b342103cf6a557268387e944d95"),
                      (161, "07adc538a36f50258a268962c0d627a69cba9b342103cf6a557268387e944d95"),
                      (182, "07adc538a36f50258a268962c0d627a69cba9b342103cf6a557268387e944d95"),
                      (183, "d11c90b4701af7f2766ae1e1e6504405aa829575faf9895af8804b88a03a798a")]),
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
