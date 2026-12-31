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
}
