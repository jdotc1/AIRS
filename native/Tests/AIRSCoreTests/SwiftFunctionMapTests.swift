import Foundation
import XCTest
@testable import AIRSCore

/// What the tables of `SwiftFunctionMapTableTests` cannot show about the function map: the typed document, its
/// decoding, and images that are damaged here. Which function each table holds is theirs.
final class SwiftFunctionMapTests: XCTestCase {
    private func read(_ name: String) throws -> SwiftFunctionMap {
        try SwiftFunctionMapReader().read(SwiftMetadataFixtures.image(name))
    }

    private func refusal(_ data: Data) -> String? {
        do { _ = try SwiftFunctionMap.decode(data); return nil }
        catch let refusal as SwiftMetadataRefusal { return refusal.code }
        catch { return "other" }
    }

    func testEveryImageReadsAccountsAndDecodes() throws {
        for name in SwiftMetadataFixtures.names {
            let bytes = try SwiftMetadataFixtures.image(name)
            let both = try SwiftFunctionMapReader().readWithMetadata(bytes)
            let map = both.functions
            XCTAssertEqual(map.types.map(\.address), both.metadata.types.map(\.address), name)
            XCTAssertEqual(map.protocols.map(\.address), both.metadata.protocols.map(\.address), name)
            XCTAssertEqual(map.conformances.map(\.address), both.metadata.conformances.map(\.address), name)
            let entries = map.entries
            XCTAssertEqual(entries.total, entries.functions + entries.imported + entries.empty + entries.declined, name)
            for section in map.sections {
                XCTAssertEqual(section.records, section.read + section.declined.values.reduce(0, +), name)
            }
            let data = map.canonicalData()
            XCTAssertEqual(data.last, 10, name)
            XCTAssertTrue(data.allSatisfy { $0 == 10 || (0x20...0x7e).contains($0) }, name)
            let decoded = try SwiftFunctionMap.decode(data)
            XCTAssertEqual(decoded, map, name)
            XCTAssertEqual(decoded.canonicalData(), data, name)
        }
        let plain = try read("plain-c")
        XCTAssertTrue(plain.sections.isEmpty && plain.types.isEmpty && plain.entries.total == 0)
        XCTAssertTrue(plain.isComplete)
        XCTAssertTrue(String(decoding: plain.canonicalData(), as: UTF8.self).contains(#""declinedParts":{}"#))
    }

    func testImageWithoutChainedFixups() throws {
        let map = try read("kinds-no-chained")
        XCTAssertFalse(map.isComplete)
        XCTAssertGreaterThan(map.entries.declined, 0)
        XCTAssertEqual(map.entries, map.countedEntries)
    }

    func testDecodeRefusesAChangedDocument() throws {
        let map = try read("library")
        let data = map.canonicalData()
        let text = String(decoding: data, as: UTF8.self)
        func changed(_ old: String, _ new: String) -> Data {
            XCTAssertTrue(text.contains(old), old)
            return Data(text.replacingOccurrences(of: old, with: new).utf8)
        }
        XCTAssertNil(refusal(data))
        var byte = data
        byte[byte.startIndex] = UInt8(ascii: "[")
        XCTAssertEqual(refusal(byte), "invalidDocument")
        XCTAssertEqual(refusal(changed(#""total":36"#, #""total":37"#)), "invalidDocument")
        XCTAssertEqual(refusal(changed(#""read":11"#, #""read":10"#)), "invalidDocument")
        XCTAssertEqual(refusal(changed(#""kind":"airs.swift-function-map""#, #""extra":1,"kind":"airs.swift-function-map""#)),
                       "invalidDocument")
        XCTAssertEqual(refusal(changed(#""methodTableOffset":11"#, #""extra":1,"methodTableOffset":11"#)),
                       "invalidDocument")
        XCTAssertEqual(refusal(data.dropLast()), "invalidDocument")
    }

    /// M does not check these sections against their segments, so this reader has to.
    func testDamagedSectionsOfAsyncParts() throws {
        let bytes = try SwiftMetadataFixtures.image("generics")
        let name = Array("__swift_as_entry".utf8)
        let header = try XCTUnwrap(bytes.indices.first { bytes[$0...].starts(with: name) })
        func damaged(at offset: Int, _ value: UInt64) throws -> SwiftMetadataSection {
            var copy = bytes
            for byte in 0..<8 { copy[header + offset + byte] = UInt8(value >> (8 * byte) & 0xff) }
            let map = try SwiftFunctionMapReader().read(copy)
            XCTAssertEqual(try SwiftFunctionMap.decode(map.canonicalData()), map)
            XCTAssertEqual(map.asyncEntries.count, map.sections.first { $0.name == "__swift_as_entry" }?.read)
            return try XCTUnwrap(map.sections.first { $0.name == "__swift_as_entry" })
        }
        let whole = try XCTUnwrap(read("generics").sections.first { $0.name == "__swift_as_entry" })
        XCTAssertEqual(try damaged(at: 32, whole.address + 2).declined, ["misalignedAddress": 1])
        XCTAssertEqual(try damaged(at: 40, .max).declined, ["unmappedAddress": 1])
        XCTAssertEqual(try damaged(at: 32, .max - 3).declined, ["unmappedAddress": 1])
        let short = try damaged(at: 40, whole.bytes - 2)
        XCTAssertEqual(short.declined, ["partialRecord": 1])
        XCTAssertEqual([short.records, short.read], [whole.records, whole.read - 1])
    }

    func testImportedDeclarations() {
        func name(_ symbol: String) -> String {
            switch SMDeclaration(symbol: symbol) {
            case .declined(let reason): reason
            case .calleeAllocated: "calleeAllocated"
            case .open: "open"
            case .plain, .async: "other"
            }
        }
        XCTAssertEqual(name("$s1M1CC3runyyFTq"), "open")
        XCTAssertEqual(name("$s1M1CC1xSivyTq"), "calleeAllocated")
        XCTAssertEqual(name("$s1M1CC1xSivxZTq"), "calleeAllocated")
        XCTAssertEqual(name("$s1M1CCyS2iciyTq"), "calleeAllocated")
        XCTAssertEqual(name("$s1M1CC1xSivgTq"), "open")
        XCTAssertEqual(name("$s1M1CC3runyyF"), "importedSymbolKind")
        XCTAssertEqual(name("_objc_msgSendTq"), "importedSymbolKind")
    }

    func testHostileImages() throws {
        let images = try SwiftMetadataFixtures.names.map { ($0, try SwiftMetadataFixtures.image($0)) }
        DispatchQueue.concurrentPerform(iterations: images.count) { index in
            let (name, bytes) = images[index]
            var state = 0x9e37_79b9_7f4a_7c15 + UInt64(index)
            func random(_ bound: Int) -> Int {
                state ^= state << 13; state ^= state >> 7; state ^= state << 17
                return Int(state % UInt64(bound))
            }
            func attempt(_ bytes: [UInt8], _ label: String) {
                let start = Date()
                do {
                    let map = try SwiftFunctionMapReader().read(bytes)
                    XCTAssertEqual(map.entries, map.countedEntries, label)
                }
                catch is SwiftMetadataRefusal {}
                catch { XCTFail("\(label): \(error)") }
                XCTAssertLessThan(Date().timeIntervalSince(start), 5, label)
            }
            for cut in 0..<40 { attempt(Array(bytes.prefix(bytes.count * cut / 40)), "\(name) cut \(cut)") }
            guard let image = try? SMImage(bytes), let map = try? SwiftFunctionMapReader().read(bytes)
            else { return XCTFail(name) }
            // What this reader walks: the descriptors, the witness slots and the lists of async parts.
            var places: [(UInt64, Int)] = map.types.map { ($0.address, 160) }
            places += map.protocols.map { ($0.address, 96) }
            places += map.conformances.map { ($0.address, 96) }
            places += map.conformances.flatMap(\.witnesses).map { ($0.address, 8) }
            places += map.sections.map { ($0.address, Int($0.bytes)) }
            if places.isEmpty { return }
            for _ in 0..<100 {
                let (address, size) = places[random(places.count)]
                guard size > 0, let region = image.region(address) else { continue }
                var copy = bytes
                let at = region.offset + random(min(size, region.available))
                copy[at] = UInt8(random(256))
                attempt(copy, "\(name) byte \(at)")
            }
        }
    }

    func testRefusalsOfTheImage() throws {
        var bytes = try SwiftMetadataFixtures.image("plain-c")
        bytes[4] = 7
        XCTAssertThrowsError(try SwiftFunctionMapReader().read(bytes)) {
            XCTAssertEqual($0 as? SwiftMetadataRefusal, SwiftMetadataRefusal(code: "unsupportedCPU"))
        }
    }
}
