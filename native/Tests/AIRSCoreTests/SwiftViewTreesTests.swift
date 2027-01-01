import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "d15aeabad9c957defe8844c7f2fb0358ac0f6fcec17975f779b40862ac0a4229",
        "forms-o": "0f12a523154d80c586fff911301cb630e9e17c49b8e5bc9942dfbdc7222514ee",
        "forms-onone": "8c7e6011fc501c438416332e50c9901140189f933bbe6d81526b1a522372cad7",
        "forms-osize": "9bc4c05965acd24ab0899ff32690c83d8f3f45fa7039a8734268f35c0c5c4bf0",
        "kept-arm64e": "16be5df670c99157089d972fc885e279497325712917b9d67b43727a286e3e5c",
        "kept-o": "d22cec00c95e262b3beb7df516b849c60d87fb65e3c0d7b4625afe907ea44241",
        "kept-onone": "dc62d1525ff518e4291bfa8330fea77cac5e6d3bc21baac44196e23c9b1480d6",
        "kept-osize": "1b3dd0d27ad40c71c4d00af6a39c9eda9f3a914134bc98bc8346d3e480017f52",
        "orchard-arm64e": "62e908b32f99d2494a3c7f64f14ec14ab6240314a3a87f0679387b2403e4bae1",
        "orchard-o": "ebea76d1ba9e7a11c5cd08c246d1efca291df5bad626464d105b5eb2082be9e3",
        "paths-arm64e": "95da7134a3d017683218526ed275f2366c2378c6fd6bec85fae3e9f523b52c80",
        "paths-o": "9715a15617449d7ae706a183270bbf40a36218230b16e245217512188b8eb01c",
        "paths-onone": "dda7d11cb9a013d61e619fe01267b21ad96a62d49d05f270c0dbea0704b8393e",
        "paths-osize": "95a5164937b7fbf988da270dd1a867111f7fb84c9846b6f05445d8f326e533c4",
        "shelf-arm64e": "1deca46ce483c6e596ad9be3a82171b7ab8cd6025f736999e4593c310df6788d",
        "shelf-o": "bd5854d9a671bc3cdff3133dced518547f92aeec866a3fd97b98e83f99a19df9",
        "shelf-onone": "ca9a8bc35b803c57465077294882627cc091fcc1eb26721f2d38b755e0c55d55",
        "shelf-osize": "b6cfb49351934169fc004d4dbd1464537d59dd47b9c7bff91cc44ffc230397f1",
        "slots-arm64e": "bea35af42b36e25060a4a6a83650c25140591f0ffa421bc7fd8544583456dfb1",
        "slots-o": "99028524a707cc1f1968f427fe23bc43d45ce630e1960d956905630908b49310",
        "slots-onone": "bab19bf5528d1ffaf441932e83b394f809b0fb6e880657f8eecfba084e758267",
        "slots-osize": "673723e73c06e49662fb6ea41c546e064d5d1237857f94902009bbc9c0268e3f",
        "stored-arm64e": "2960eb97abbdc9cbdac82dfea9d4fc8c924ea8034d8016e113e170d9c2f49187",
        "stored-o": "1043602a5441b320fb294ff3c84b7af1adbe073c85e195c1515f9aa9dcca1e43",
        "stored-onone": "65152c7a176c1a1f1f92ae38c30d266ce61adc8aa63488b62089f5814d8cd9db",
        "stored-osize": "6a13108ecb9153f932198160ddf43db3efd8a5d7f72a001b08a429997091519b",
        "views-arm64e": "deabf0af49216a605595bf4cf67d95d1a0da48bed4f4e023dff4f7a3ccf22b37",
        "views-o": "48ff7b22760b5dc4b874621d8391afb6b90258cd20076d3504e039efaf5bd638",
        "views-onone": "afd09dba28f48d40b09639cb6ef74166801ea6025e24d1ce321f1628e884e446",
        "views-osize": "515851ff2cd26bd1979b8e37d555853787f4d3b56a1ff75ed38ab566051f9b50",
        "words-arm64e": "e2444f95c27c7a41528c088958c4f0729b091af15fb9a82138386d0800764279",
        "words-o": "1e9b7ee5307055bc3f22fec600cf31802d2df011a7f2dd25a1316ae1a2aa5214",
        "words-onone": "433075fb9900b03f64d63851f9761679e5b24144dd35e730e5391bba33a294bb",
        "words-osize": "2680333ccf80c0914800add7dfd8054caf40e05f5be9315a993d398a9a5c8105",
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
        for (bytes, digest) in [(apps, "aaa601b95e2e0cb147db854e30d6798f119d7447a69732ac3f31dea711251755"),
                                (unlisted, "b29211e4323f4f361c44280ea9b8281d6f3f530234b7929d10533aa439a1ecc3"),
                                (kept, "8676bc00f6fa65813c42f768fc9befdbe3ec29e9f7342ed2a3e8d86979eccfde")] {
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
        for (bytes, digest) in [(closure, "f843fc1c375bb1401814359b5b27aeee7bf44c1ccb9ab818b8f4582b8e141009"),
                                (shared, "f9c23d94181c9e8d4bf68c3a13b17a49b6867ddcdfa3de731babdc0c01c1a77b")] {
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
            (views, [(0, "b390f0e5ef1ae8f0393a21a0a8cb7be6acdc3dc5bd1bc3e6222f37f8cc550b7d"),
                      (1, "b390f0e5ef1ae8f0393a21a0a8cb7be6acdc3dc5bd1bc3e6222f37f8cc550b7d"),
                      (7, "ed245cd32e9da308d1241995960cc45dae7dcdfe48d1b4fb61b399481217ba87"),
                      (74, "138201685dae3f5a7fb3522ce88905eb27983d591b567b530c5afd6fb43c8d23"),
                      (147, "0cbb1eb9ee250dd381785e20c53d4d20ece449d16590c17dc4e50f561674ba37"),
                      (148, "8f563f37139059e0676c6d7b419abaeed3e554099c25d17217183c1c4c88e700"),
                      (149, "8f563f37139059e0676c6d7b419abaeed3e554099c25d17217183c1c4c88e700"),
                      (161, "8f563f37139059e0676c6d7b419abaeed3e554099c25d17217183c1c4c88e700"),
                      (174, "8f563f37139059e0676c6d7b419abaeed3e554099c25d17217183c1c4c88e700"),
                      (175, "48ff7b22760b5dc4b874621d8391afb6b90258cd20076d3504e039efaf5bd638")]),
            (apps, [(14, "a77678c5c3e5c0d1c0bebf55d353d0b86e7163f03107f975b66343c9e1920d66"),
                      (0, "e990dc90ede496f28eeefa7f033a5bd8001bc8c35f1b3eac39ad4e200fcb0517"),
                      (1, "e990dc90ede496f28eeefa7f033a5bd8001bc8c35f1b3eac39ad4e200fcb0517"),
                      (7, "882f80d076d31dd2b286f1ec5316d64e6b1d1fb30d7ae45f2357705a35da2fbb"),
                      (75, "137958a2ad9a4fa11ac11a70f7f8240e5afbda66d81de9fb658b7cfe02e1ef76"),
                      (147, "2ed2254ffe7391f42187621e5fb4db938ab37f58d3d1b7bb7e7e394ae6cf95f4"),
                      (148, "f91f68815fbe61f07c317790141b64075b26676efafa0e263c743be30407c610"),
                      (149, "f91f68815fbe61f07c317790141b64075b26676efafa0e263c743be30407c610"),
                      (150, "ed9c70762828dfb6596cb2e56610399175fdbd468afe371e995a198430dc5780"),
                      (151, "ed9c70762828dfb6596cb2e56610399175fdbd468afe371e995a198430dc5780"),
                      (161, "ed9c70762828dfb6596cb2e56610399175fdbd468afe371e995a198430dc5780"),
                      (172, "ed9c70762828dfb6596cb2e56610399175fdbd468afe371e995a198430dc5780"),
                      (173, "aaa601b95e2e0cb147db854e30d6798f119d7447a69732ac3f31dea711251755")]),
            (forms, [(0, "af5d89d7521d8e94c35e004b8b25cd412e382cec8aad10d281f871eae09c0ffe"),
                      (1, "af5d89d7521d8e94c35e004b8b25cd412e382cec8aad10d281f871eae09c0ffe"),
                      (7, "519afa049ae19de35d06cf5af7d9c06c5162fbc3e5508651f681565ca03fbdca"),
                      (69, "eee3b3ba7f0eb3239ba561f69125afcd546ffdb4bf3ace56134e94d22e02ee7f"),
                      (138, "c95d8022c59270991013e0beee65c608f29aea1ae03d69f578e686a9be9be42e"),
                      (139, "fb517096556e5b7fe12b12958c00c6b07c21615a67b6b2b14417f34fb19c9644"),
                      (140, "fb517096556e5b7fe12b12958c00c6b07c21615a67b6b2b14417f34fb19c9644"),
                      (161, "fb517096556e5b7fe12b12958c00c6b07c21615a67b6b2b14417f34fb19c9644"),
                      (182, "fb517096556e5b7fe12b12958c00c6b07c21615a67b6b2b14417f34fb19c9644"),
                      (183, "0f12a523154d80c586fff911301cb630e9e17c49b8e5bc9942dfbdc7222514ee")]),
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
