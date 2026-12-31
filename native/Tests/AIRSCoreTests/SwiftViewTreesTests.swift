import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "c2a4e25f6cee7ba31a89af202b99a943159de73849bfe661d20b782f968f7a6e",
        "forms-o": "54228bcfe58ca78e93d6d514733e58b05768bac0bd4120a9cfd0e6d5b2f356bc",
        "forms-onone": "90e8159f178f06ca5a13676495742d58bcb149b27910799db7091f5b04062c69",
        "forms-osize": "13cf73a8b352c9d662c6ed3a59f8a3e9736dd8be6d309e954becedff59b41911",
        "shelf-arm64e": "a155a33b1157302eb8d654e3c375e3209476ee5bd3332169d284c05c8ec758c2",
        "shelf-o": "0ca0f6022d01358a4d83aed28f690698f3c717e8146e37f0793983f8b178b1f1",
        "shelf-onone": "da3ffc5bb530ce3a9840565d4f755f18d92e5761647a9b0929abdc2ff0b33171",
        "shelf-osize": "a37fbacfde992f23a86bb2b302421bfb201595140c3809856686fd159435cd55",
        "views-arm64e": "5cbc6456e9a13cd4fd53d7e33016f19ad34fce82a5ee9c334bf2148bac5b45fd",
        "views-o": "90ee255d3b2f21e378a22c8ece11cee2b0525195bd7575be8eed0a4be6691bd8",
        "views-onone": "a2bddbbe33b7579827136dbb803f1bd4401690d63ae9ad8ab5d2734f034fa238",
        "views-osize": "3ed70e3c30d425345cd5e62ef6a353627241db2597b39d9f97d7021f639bcbce",
        "words-arm64e": "5a3534c91bfb477ab3fd850db6acfc4c05fe59de3841267310f8980875a021e4",
        "words-o": "2303286f6f9be90a238ea3584dc240abcd55024e2f7f4f6cdfc735286d5e6a81",
        "words-onone": "93e7c482ad2536ec08227579e6a6b54c4f5fb17585f8b81bad115607634f8f9f",
        "words-osize": "13b128bbad3e8ffa55ac988a313e9d296c39203bf8941e836aa84f7e2317cf69",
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
}
