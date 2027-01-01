import Foundation
import XCTest
@testable import AIRSCore

final class SwiftFunctionNamesTests: XCTestCase {
    private let images = SwiftMetadataFixtures.folder.deletingLastPathComponent()
        .appendingPathComponent("swift-function-map/images")

    func testEveryHeldFunctionHasTheRoleWordsOfItsEntries() throws {
        var sawMethod = false, sawWitness = false
        for file in try FileManager.default.contentsOfDirectory(at: images, includingPropertiesForKeys: nil)
        where file.pathExtension == "macho" {
            let read = try SwiftFunctionMapReader().readWithMetadata([UInt8](Data(contentsOf: file)))
            let names = SwiftFunctionNames(read.functions, read.metadata)
            let held = Set(read.functions.writtenFunctions.compactMap(\.function))
            XCTAssertEqual(names.addresses, held.sorted(), file.lastPathComponent)
            for address in held {
                let places = names.places(address)
                XCTAssertFalse(places.isEmpty)
                XCTAssertEqual(names[address], places.first?.summary)
                XCTAssertEqual(places.map(\.order), places.map(\.order).sorted())
            }
            for type in read.functions.types {
                for method in type.methods {
                    guard let address = method.function.function else { continue }
                    let place = try XCTUnwrap(names.places(address).first {
                        $0.table == "method table" && $0.typeName == type.name && $0.position == method.index + 1
                    }, type.name)
                    XCTAssertTrue(place.summary.contains("ethod \(method.index + 1) of "), place.summary)
                    XCTAssertTrue(place.short.hasSuffix("method \(method.index + 1)"), place.short)
                    sawMethod = true
                }
            }
            sawWitness = sawWitness || read.functions.conformances.contains { !$0.witnesses.isEmpty }
            XCTAssertNil(names[0])
            XCTAssertTrue(names.places(0).isEmpty)
        }
        XCTAssertTrue(sawMethod)
        XCTAssertTrue(sawWitness)
    }
}
