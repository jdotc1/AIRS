import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "18c224038384000b3e3150d4d36c3552f2d586c4acc7dea5d62fafc3bfdf635d",
        "forms-o": "b098b42246c0adaa0367d0c6a2a479aac503bab486947a893921bc0d83506c9e",
        "forms-onone": "d6fe20f4436d23c3050a6bfd49e48ab7f6b2727e6449f3f7ba3da9681a812cdb",
        "forms-osize": "2f81e51587d266714d64abbca6bcddedd58d6fd5665999d57c982ef8f944a1e2",
        "kept-arm64e": "923f9e846e92f3a7d8244e0c731e1b399fc7f27e669abddac9cdc3329dbde379",
        "kept-o": "441117dc637360245bcf46d54a2b21a65b671885506ffe7351841caf4c012e19",
        "kept-onone": "dc653405863e2bd46da3e707f617ad6d67ab7f448fe6b9c0b71734ac5d2b6d8e",
        "kept-osize": "65da59f9e033f86ce7ad3198b9cb5f7ec5218edb03fba0d18347e362a450fdbd",
        "paths-arm64e": "f3c8dba9f83a5f90e13deabccf9b31b26b05202e8768b3ac1f28aae9df38f9bd",
        "paths-o": "a5fd6423bfd9e0c4d1ade3265955b501eb36a9a895519a4ea978006a913067d4",
        "paths-onone": "3377bbdcdf2f759d015a52caba51fb578e673e46c620c26b4cdff3854473872d",
        "paths-osize": "ceff016fb2e8985ea5a0a76678879279fc4456b1cd11daeac4d2697401db3046",
        "shelf-arm64e": "17ae9b04127f37029c5a8a5057562e5f25bc02cb652f54f7a52406d9cd1e209b",
        "shelf-o": "f37ab16071569330a52e3b7d6af35072f415d6009af258ca8b955b1daa6a2132",
        "shelf-onone": "fd506cb44e8360acaeee9bf87ddb934fdba90ac90e8d7b4f612e476ffa977741",
        "shelf-osize": "2a83c2bff2aa60a50e908a58445113f67e8ba494891d9f0d2e750de98dd7c766",
        "views-arm64e": "3ea8b9c371f70276612d0f574e568edecd6cc0d4706e19d2b5e8919d8573f8fe",
        "views-o": "8dff368bbada0464a39e5d18a4a228455522fe2601e230540538474372615793",
        "views-onone": "7e919dc9694919fc50b1a08d64f05503203d8c1f107dbe136adfa148476d6a60",
        "views-osize": "9348e279848ddf48d5f22e0ab7f21291fa1272c5f6c875f477c0f881c26fb36b",
        "words-arm64e": "d6bf130511f73d2da99528464fa1041d9fa0f84a87dc9e5e4ba70b1dc24e3ff8",
        "words-o": "9de1bace83f064a578e5147163b1ccde7a05aab77f04ebbccd0315f88988f548",
        "words-onone": "cfdc7cf457ffe572a7344e6ae4004a2bb67d14bf69241983f2443c86a266c77f",
        "words-osize": "1ef55bccbe98a25829d76d5839621b8cc97bdd8ea6298273b231c2e7754722c6",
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
        for (bytes, digest) in [(apps, "206cde99b82d5ae6d36810fdbcbba35203b6dc5a8f44be5681857fa4e1106a4c"),
                                (unlisted, "be9da950f46e26d7476d5f60fbb4602eecc1ccf098a18e89afda27e7e8230871")] {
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
        for (bytes, digest) in [(closure, "6613f15d58dd01327fe6fb454f5226357b446764a3913af5fc7aca23217de41d"),
                                (shared, "1aaae67cd2b60faaeeeaf6e8eb09d1e6e798e3585fb559f7ea00d139369d3fa2")] {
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
            (views, [(0, "8add76fe179eb462425be0c8b78f9734b7470033e739fe4123e968487bb3ccb9"),
                      (1, "8add76fe179eb462425be0c8b78f9734b7470033e739fe4123e968487bb3ccb9"),
                      (7, "06a6e534c8f00b6fff1f88ae14d094fbbddc3fad8af4f953a28f39e05ad9b140"),
                      (74, "d7b2d9ece1d911c72cbcfb25313ecd5de8ea204bdee196a145eee86754ebf092"),
                      (147, "c0509871a5faee4046d380a8f6d2f1eefdff1b5574bc3cd4155d2f8c60e7ade5"),
                      (148, "9139f4f15c79ac210e28c09cbb173d173aaad17a617fb64fc1827e5dc05c3b8d"),
                      (149, "9139f4f15c79ac210e28c09cbb173d173aaad17a617fb64fc1827e5dc05c3b8d"),
                      (161, "9139f4f15c79ac210e28c09cbb173d173aaad17a617fb64fc1827e5dc05c3b8d"),
                      (174, "9139f4f15c79ac210e28c09cbb173d173aaad17a617fb64fc1827e5dc05c3b8d"),
                      (175, "8dff368bbada0464a39e5d18a4a228455522fe2601e230540538474372615793")]),
            (apps, [(14, "10d030532eec894e2c32d7253df84ecfa44607088a040f0369690a5e6a7362dd"),
                      (0, "1501745fc8c1506ee686282efaafd309a91fa502ebe4dc3fe9a5754e59d98d53"),
                      (1, "1501745fc8c1506ee686282efaafd309a91fa502ebe4dc3fe9a5754e59d98d53"),
                      (7, "4cb870802803bc3fc5e8b357d27b4bc6a2a5b8649b41e4d4d38e4100401e1294"),
                      (75, "2adab1c43e6db00c150708b031f3a5a03cff843120f0cfa2e8712c934ae46234"),
                      (147, "02c97baae0bdcc45f56e544b22c1a3479d9dc8a069fb826459d02c7138e350da"),
                      (148, "7a285d92248068fe934a48be4089fddcbad95771fe5406863f9bb3fe5d72af9a"),
                      (149, "7a285d92248068fe934a48be4089fddcbad95771fe5406863f9bb3fe5d72af9a"),
                      (150, "0212cb51d9950dfb9a81a34776194dfd1b4e6e979a6b3f39a0ebb78ee887486b"),
                      (151, "0212cb51d9950dfb9a81a34776194dfd1b4e6e979a6b3f39a0ebb78ee887486b"),
                      (161, "0212cb51d9950dfb9a81a34776194dfd1b4e6e979a6b3f39a0ebb78ee887486b"),
                      (172, "0212cb51d9950dfb9a81a34776194dfd1b4e6e979a6b3f39a0ebb78ee887486b"),
                      (173, "206cde99b82d5ae6d36810fdbcbba35203b6dc5a8f44be5681857fa4e1106a4c")]),
            (forms, [(0, "1005dc5d26eb44df7b956fd9c689576af59222d9a729fd5fd70cf288295e5a6e"),
                      (1, "1005dc5d26eb44df7b956fd9c689576af59222d9a729fd5fd70cf288295e5a6e"),
                      (7, "8092b03637c4b699a378a2d33c8e04cc20252ce4ea77d12b5db6953748292d2a"),
                      (69, "138b8fbfe4e01f62cf319fbf0b3c608e1dfbbe57aa2ae1d4e65d61f181e624d5"),
                      (138, "7b196810c8fdb8b683d80d407b7b54bfc67132030ac40c5e8fdf6c64762c0e09"),
                      (139, "0eaadb6bb3f31801a8a33814a8d4da69c437cfaced5a72492e48a2f466660517"),
                      (140, "0eaadb6bb3f31801a8a33814a8d4da69c437cfaced5a72492e48a2f466660517"),
                      (161, "0eaadb6bb3f31801a8a33814a8d4da69c437cfaced5a72492e48a2f466660517"),
                      (182, "0eaadb6bb3f31801a8a33814a8d4da69c437cfaced5a72492e48a2f466660517"),
                      (183, "b098b42246c0adaa0367d0c6a2a479aac503bab486947a893921bc0d83506c9e")]),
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
