import CryptoKit
import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same but for captured values.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "18c224038384000b3e3150d4d36c3552f2d586c4acc7dea5d62fafc3bfdf635d",
        "forms-o": "b098b42246c0adaa0367d0c6a2a479aac503bab486947a893921bc0d83506c9e",
        "forms-onone": "d6fe20f4436d23c3050a6bfd49e48ab7f6b2727e6449f3f7ba3da9681a812cdb",
        "forms-osize": "2f81e51587d266714d64abbca6bcddedd58d6fd5665999d57c982ef8f944a1e2",
        "kept-arm64e": "11e52f1ffd0e0ab2504ee598eb0db0c28a65434a7636173a1e0697f714dcf4b1",
        "kept-o": "0057440a997a50b1e1b252d320cc4b86b8fb27699fd0bfe5949bc76aedf289ac",
        "kept-onone": "e11ebc6a750359a598d83972b56e8e8b794215420dff721fee466d81548f706c",
        "kept-osize": "344ca28443d4d6a44996f7c6c36e9e6d76dd8d2e462523d3048f6d93869e7429",
        "paths-arm64e": "f3c8dba9f83a5f90e13deabccf9b31b26b05202e8768b3ac1f28aae9df38f9bd",
        "paths-o": "a5fd6423bfd9e0c4d1ade3265955b501eb36a9a895519a4ea978006a913067d4",
        "paths-onone": "3377bbdcdf2f759d015a52caba51fb578e673e46c620c26b4cdff3854473872d",
        "paths-osize": "ceff016fb2e8985ea5a0a76678879279fc4456b1cd11daeac4d2697401db3046",
        "shelf-arm64e": "cadb015fea757b106349d9f838c70287e177da646ad0ee918f931d199da9e23b",
        "shelf-o": "5339c06f2b6fdd8dfd8b202e583c016017965b0bcabd2405ad15c267669511de",
        "shelf-onone": "84eb7c2e035b418e95281521b3695e3242df910b220304fc9948c3261619b60f",
        "shelf-osize": "bcbc66a23e28e500638eba1146b64916afa551c266bd3cc618923a60b6a93374",
        "views-arm64e": "ae0f23a95e778f26ab096a03127bc0b139817530e8b8a5e6ad6823abe65052ab",
        "views-o": "7dd92ae1e20ca15de97ecb32ede4a02f8d41471c4ce01252f4e7b32e14ccee63",
        "views-onone": "7e919dc9694919fc50b1a08d64f05503203d8c1f107dbe136adfa148476d6a60",
        "views-osize": "4b7ee970378c448cf5e666288ddb04a3ffa0403748b0a37496dc8f6f6a82762c",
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
        for (bytes, digest) in [(apps, "072c06f5492d9ced3a8dcad0a9d83afe73d7fa317ec5256eedc965a9c6d9e2b7"),
                                (unlisted, "b9253884e37c9d79db4bd1dac92b86ca33e716968e8c54808f3b9f461ef8f75c")] {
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
                                (shared, "b0cc97359505352b20f96e434e086852d92423f380f7bd0e8a10f9f79455bfee")] {
            let document = try Self.document(bytes)
            XCTAssertEqual(SHA256.hash(data: document).map { String(format: "%02x", $0) }.joined(), digest)
        }
    }
}
