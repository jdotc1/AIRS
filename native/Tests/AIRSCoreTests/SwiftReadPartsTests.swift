import XCTest
@testable import AIRSCore

final class SwiftReadPartsTests: XCTestCase {
    private let images = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
        .deletingLastPathComponent().deletingLastPathComponent()
        .appendingPathComponent("fixtures/swift-runtime-metadata/images", isDirectory: true)

    /// The documents a calls read hands out are the ones their own readers make.
    func testPartsAreTheBytesOfTheSingleReaders() throws {
        var compared = 0
        for url in try FileManager.default.contentsOfDirectory(at: images, includingPropertiesForKeys: nil)
            .sorted(by: { $0.lastPathComponent < $1.lastPathComponent }) where url.pathExtension == "macho" {
            let bytes = [UInt8](try Data(contentsOf: url)), name = url.lastPathComponent
            var map: SwiftFunctionMap?, metadata: SwiftMetadataDocument?, data: SwiftStaticData?
            var steps: [String] = []
            let calls: SwiftSlotCalls
            do {
                calls = try SwiftSlotCallsReader().read(bytes, progress: { progress in
                    if steps.last != progress.step { steps.append(progress.step) }
                }, part: { part in
                    switch part {
                    case .functions(let functions, let document): map = functions; metadata = document
                    case .staticData(let document): data = document
                    }
                })
            } catch { continue }
            compared += 1
            let single = try SwiftFunctionMapReader().readWithMetadata(bytes)
            XCTAssertEqual(map?.canonicalData(), single.functions.canonicalData(), name)
            XCTAssertEqual(metadata?.canonicalData(), single.metadata.canonicalData(), name)
            XCTAssertEqual(data?.canonicalData(), try SwiftStaticDataReader().read(bytes).canonicalData(), name)
            XCTAssertEqual(calls.canonicalData(), try SwiftSlotCallsReader().read(bytes).canonicalData(), name)
            XCTAssertEqual(Array(steps.prefix(3)), ["function tables", "dispatch slots", "static data"], name)
        }
        XCTAssertGreaterThan(compared, 5)
    }
}
