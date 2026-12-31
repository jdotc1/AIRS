import Foundation
import XCTest
@testable import AIRSCore

/// The native view tree reader against the digests of the documents of the images of
/// `fixtures/swift-view-trees`, which the Python reader writes byte for byte the same.
final class SwiftViewTreesTests: XCTestCase {
    private static let digests: [String: String] = [
        "forms-arm64e": "cf465baaa4c358aa61d98e6134ea01207a87cee3084902a3b5186a87b77016fb",
        "forms-o": "1a837ad3a9130e86331910687dde607375f71572603c8ce083f509d4df1ecb62",
        "forms-onone": "ffe4354e938ff0c1cfff5a7e5f5b23e5297e5b58a4877ea951d18fe4fdc4b6e4",
        "forms-osize": "86f33eca2d000202297a1d08f4cbfee4659d17658edbad39918b720d72355b1f",
        "shelf-arm64e": "4fd4d7d9b2581ce32f24f19459e68235be8a429691d73ccc98349d14975f5b86",
        "shelf-o": "1c692f1e876f35fc6c3ae0c947a0c97948aab86a54f315f85466c9607e9606b6",
        "shelf-onone": "a15661c76f69b26cdfeb4a6ff953f6b1660be69ef619d80c47009b59face7911",
        "shelf-osize": "54719f4255b56f54705cd65d487c6c8e4536afadce836b94b9430d7ca80bbf06",
        "views-arm64e": "154056441e199eaa0bbd07d64c2fe6f85972cb70fdafed0924c998fbbfd21ba0",
        "views-o": "d2ae778d49e5dd2d8d4285695d41aada3ad11613b07793da70ac2b7816f649cf",
        "views-onone": "7eb5b75091b5042560318446bd97569731667cd8f759f44b0d8adbe5305f38c3",
        "views-osize": "e647e4875124c6ef4a0b616d74a0f6579d58fccff6234c7b65aae6f1a584d327",
        "words-arm64e": "5a329fce3e4c5fabc218bdbdae1d8df13a85efb633d4ad95b29d8da7e1009ece",
        "words-o": "c9f4b872e858c26a6963bd66b592d7dcb1212ba692fd5ed8aac8d7969e6f3972",
        "words-onone": "50b9e90593935fc1e84ea37c6c5a1b6c6d482216d8fe26f17944f92a6628c059",
        "words-osize": "0f01e4432b548ecfb2f345a09b413b9eb5a78bae36d1c334dbdab28f6b76a125",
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
