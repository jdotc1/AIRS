import Foundation

public extension ComparisonReport {
    /// Verifies manual row labels against admitted source findings, not binary bytes.
    /// Matching, authenticity, nonmanual rows and summary integrity remain separate.
    func validateManualPairChanges(baselineData: Data, currentData: Data) throws {
        try validateManualPairCompatibility(baselineData: baselineData, currentData: currentData)
        let before = try AuditReport.decode(baselineData)
        let after = try AuditReport.decode(currentData)
        // Unknown model labels are still wire facts. Swift canonical Unicode
        // equivalence must not collapse distinct Python model identities.
        let exactModels = before.generator.analysisModelVersion.utf8.elementsEqual(after.generator.analysisModelVersion.utf8)
            && before.image.architecture.utf8.elementsEqual(after.image.architecture.utf8)
        guard comparison.modelCompatible == exactModels else {
            throw ReportError.invalidContents("Model compatibility contradicts exact source model labels.")
        }
        let configurationsDiffer = try admittedComparisonConfigurationsDiffer(baselineData: baselineData, currentData: currentData)
        var oldByID: [String: Finding] = [:], newByID: [String: Finding] = [:]
        for finding in before.findings { oldByID[finding.id] = finding }
        for finding in after.findings { newByID[finding.id] = finding }
        for row in changes where row.matchBasis == "manual_review" {
            guard let oldID = row.baselineID, let newID = row.currentID,
                  let old = oldByID[oldID], let new = newByID[newID] else {
                throw ReportError.invalidContents("Manual change endpoints are unavailable.")
            }
            let expected: String
            if !exactModels || configurationsDiffer {
                expected = "ambiguous"
            } else {
                let rule = comparison.observationRule
                expected = try FindingObservationSignature(old, rule: rule)
                    == FindingObservationSignature(new, rule: rule) ? "unchanged" : "changed"
            }
            guard row.change == expected else {
                throw ReportError.invalidContents("Manual row change label contradicts its selected source finding signatures.")
            }
        }
    }
}

/// Internal reuse only: both inputs must already pass configuration admission.
func admittedComparisonConfigurationsDiffer(baselineData: Data, currentData: Data) throws -> Bool {
    try manualChangeConfiguration(baselineData) != manualChangeConfiguration(currentData)
}

private func manualChangeConfiguration(_ data: Data) throws -> NSDictionary? {
    // Compatibility has already admitted the bounded original configuration.
    guard let object = try JSONSerialization.jsonObject(with: data) as? NSDictionary else {
        throw ReportError.invalidContents("Expected a saved source report object.")
    }
    return object["analysis_config"] as? NSDictionary
}

private struct ManualRelativeAddress: Equatable {
    let belowStart: Bool
    let magnitude: UInt64

    init(_ address: UInt64, start: UInt64) {
        belowStart = address < start
        magnitude = belowStart ? start - address : address - start
    }
}

private func manualAddress(_ text: String) throws -> UInt64 {
    guard text.hasPrefix("0x"), let value = UInt64(text.dropFirst(2), radix: 16) else {
        throw ReportError.invalidContents("Invalid manual source address.")
    }
    return value
}

/// One compared text. `exact` holds the wire bytes; every other case is what
/// finding-observation-v2 reads from one producer's exact form. A read form never
/// equals wire bytes, even bytes that look like a rewritten form.
private enum ObservationText: Equatable {
    case exact(Data)
    case constantInside(ManualRelativeAddress)
    case targetInside(word: UInt32, target: ManualRelativeAddress)
    case targetOutside(wordWithoutDisplacement: UInt32)
    case addressWord(wordWithoutDisplacement: UInt32)
    case metadataRange(ManualRelativeAddress, ManualRelativeAddress, encoding: UInt32, mode: Data)
    case dwarfEncoding(UInt32)
}

/// Reads the bytes of one producer form from left to right. Bytes, not characters,
/// so canonical Unicode equivalence cannot make two different texts equal.
private struct ProducerText {
    private let bytes: [UInt8]
    private var position = 0

    init(_ text: String) { bytes = Array(text.utf8) }

    var isFinished: Bool { position == bytes.count }

    mutating func literal(_ text: String) -> Bool {
        guard bytes[position...].starts(with: text.utf8) else { return false }
        position += text.utf8.count
        return true
    }

    /// Python `{:#x}`: lowercase, no leading zeros, at most 64 bits.
    mutating func address() -> UInt64? {
        guard literal("0x") else { return nil }
        let first = position
        guard let run = digits(), run.count == 1 || bytes[first] != UInt8(ascii: "0") else { return nil }
        return run.value
    }

    /// Python `0x{:08x}`: exactly eight lowercase digits.
    mutating func word() -> UInt32? {
        guard literal("0x"), let run = digits(), run.count == 8 else { return nil }
        return UInt32(exactly: run.value)
    }

    /// Consumes the whole run of lowercase digits; more than 16 is not a 64-bit number.
    private mutating func digits() -> (value: UInt64, count: Int)? {
        var value: UInt64 = 0, count = 0
        while position < bytes.count {
            let byte = bytes[position], digit: UInt8
            switch byte {
            case UInt8(ascii: "0")...UInt8(ascii: "9"): digit = byte - UInt8(ascii: "0")
            case UInt8(ascii: "a")...UInt8(ascii: "f"): digit = byte - UInt8(ascii: "a") + 10
            default: return count == 0 ? nil : (value, count)
            }
            guard count < 16 else { return nil }
            value = value << 4 | UInt64(digit)
            count += 1
            position += 1
        }
        return count == 0 ? nil : (value, count)
    }
}

/// The displacement field of each branch whose target a refusal can record.
private func branchDisplacementMask(_ word: UInt32) -> UInt32? {
    if word & 0x7C00_0000 == 0x1400_0000 { return 0x03FF_FFFF } // B, BL
    if word & 0xFF00_0010 == 0x5400_0000 { return 0x00FF_FFE0 } // B.cond
    if word & 0x7E00_0000 == 0x3400_0000 { return 0x00FF_FFE0 } // CBZ, CBNZ
    if word & 0x7E00_0000 == 0x3600_0000 { return 0x0007_FFE0 } // TBZ, TBNZ
    return nil
}

/// The same for the PC-relative instructions that a refusal records without a target.
private func addressDisplacementMask(_ word: UInt32) -> UInt32? {
    if word & 0x1F00_0000 == 0x1000_0000 { return 0x60FF_FFE0 } // ADR, ADRP
    if word & 0x3B00_0000 == 0x1800_0000 { return 0x00FF_FFE0 } // LDR, LDRSW and PRFM of a literal
    return nil
}

/// The low 24 bits of a DWARF-mode encoding are the offset of a table entry.
private let dwarfTableOffset: UInt32 = 0x00FF_FFFF

private func constantObservation(_ text: String, start: UInt64, end: UInt64) -> ObservationText? {
    var reader = ProducerText(text)
    // The end is inside: a last call returns there.
    guard reader.literal("constant "), let value = reader.address(), reader.isFinished,
          start <= value, value <= end else { return nil }
    return .constantInside(ManualRelativeAddress(value, start: start))
}

private func targetObservation(_ text: String, start: UInt64, end: UInt64) -> ObservationText? {
    var reader = ProducerText(text)
    guard reader.literal("ARM64 instruction word "), let word = reader.word(),
          reader.literal("; preferred VM target "), let target = reader.address(), reader.isFinished,
          let mask = branchDisplacementMask(word) else { return nil }
    // The end is outside: a branch there leaves the function.
    guard start <= target, target < end else { return .targetOutside(wordWithoutDisplacement: word & ~mask) }
    return .targetInside(word: word, target: ManualRelativeAddress(target, start: start))
}

private func addressWordObservation(_ text: String) -> ObservationText? {
    var reader = ProducerText(text)
    guard reader.literal("ARM64 instruction word "), let word = reader.word(), reader.isFinished,
          let mask = addressDisplacementMask(word) else { return nil }
    return .addressWord(wordWithoutDisplacement: word & ~mask)
}

private func within(_ address: UInt64, start: UInt64, end: UInt64) -> UInt64 { min(max(address, start), max(start, end)) }

private func rangeObservation(_ text: String, start: UInt64, end: UInt64) -> ObservationText? {
    var reader = ProducerText(text)
    guard reader.literal("preferred_vm=["), let lower = reader.address(),
          reader.literal(", "), let upper = reader.address(),
          reader.literal(") encoding="), let encoding = reader.word(),
          reader.literal(" mode=") else { return nil }
    for mode in ["none", "frame", "frameless", "dwarf", "pauth_frame", "unknown"] {
        var rest = reader
        guard rest.literal(mode), rest.isFinished else { continue }
        // The part inside the function: a range also covers neighbours, which can move apart.
        return .metadataRange(ManualRelativeAddress(within(lower, start: start, end: end), start: start),
            ManualRelativeAddress(within(upper, start: start, end: end), start: start),
            encoding: mode == "dwarf" ? encoding & ~dwarfTableOffset : encoding, mode: Data(mode.utf8))
    }
    return nil
}

private func manualEvidenceText(_ value: JSONValue?, extent: (start: UInt64, end: UInt64)?) throws -> ObservationText? {
    switch value {
    case nil, .null: return nil
    case .string(let text):
        // Without an extent the document names no rule: compare the wire bytes.
        guard let extent else { return .exact(Data(text.utf8)) }
        return constantObservation(text, start: extent.start, end: extent.end)
            ?? targetObservation(text, start: extent.start, end: extent.end)
            ?? addressWordObservation(text)
            ?? rangeObservation(text, start: extent.start, end: extent.end)
            ?? .exact(Data(text.utf8))
    default: throw ReportError.invalidContents("Manual evidence values require schema 1 strings or null.")
    }
}

private func encodingObservation(_ text: String, mode: String, rule: ComparisonObservationRule?) -> ObservationText {
    if rule == .findingObservationV2, mode.utf8.elementsEqual("dwarf".utf8) {
        var reader = ProducerText(text)
        if let encoding = reader.word(), reader.isFinished {
            return .dwarfEncoding(encoding & ~dwarfTableOffset)
        }
    }
    return .exact(Data(text.utf8))
}

/// Adapts the donor comparator's observation signature while preserving AIRS's
/// raw encoding text, negative relative evidence addresses and exact wire strings.
/// Without a rule the wire strings are compared as they are.
struct FindingObservationSignature: Equatable {
    private struct EvidenceSignature: Equatable {
        let code: Data
        let expected: ObservationText?
        let observed: ObservationText?
        let address: ManualRelativeAddress?
    }

    private let verdict: AuditVerdict
    private let coverage: String
    private let mode: String
    private let scope: String
    private let encoding: ObservationText?
    private let reasons: [Data]
    private let checkedPCs: [ManualRelativeAddress]
    private let evidence: [EvidenceSignature]

    init(_ finding: Finding, rule: ComparisonObservationRule?) throws {
        let start = try manualAddress(finding.function.address)
        let extent: (start: UInt64, end: UInt64)?
        switch rule {
        case .none: extent = nil
        case .some(.findingObservationV2): extent = (start, try manualAddress(finding.function.endAddress))
        }
        verdict = finding.verdict; coverage = finding.coverage
        mode = finding.mode; scope = finding.scope
        encoding = finding.encoding.map { encodingObservation($0, mode: finding.mode, rule: rule) }
        reasons = finding.reasonCodes.map { Data($0.utf8) }.sorted { $0.lexicographicallyPrecedes($1) }
        checkedPCs = try finding.checkedPCs.map { ManualRelativeAddress(try manualAddress($0), start: start) }
        evidence = try finding.evidence.map { item in
            let expected = try manualEvidenceText(item.expected, extent: extent)
            let observed = try manualEvidenceText(item.observed, extent: extent)
            var address = try item.address.map(manualAddress)
            // The address of a metadata-range row is where its range starts.
            if let extent, [expected, observed].contains(where: { if case .metadataRange? = $0 { true } else { false } }) {
                address = address.map { within($0, start: extent.start, end: extent.end) }
            }
            return EvidenceSignature(code: Data(item.code.utf8), expected: expected, observed: observed,
                address: address.map { ManualRelativeAddress($0, start: start) })
        }
    }
}
