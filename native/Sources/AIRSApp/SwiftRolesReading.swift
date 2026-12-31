import Foundation
import AIRSCore

/// What the Swift tables of an image say beside the findings of the open report.
enum SwiftRolesState: Sendable {
    case none
    case reading
    case read(SwiftFunctionRoles, source: String)
    case failed(String)
}

struct SwiftRolesRead: Sendable {
    let roles: SwiftFunctionRoles
    /// The executable that held the slice.
    let image: URL
}

typealias SwiftRolesReader = @Sendable (URL, AuditReport) async throws -> SwiftRolesRead

enum SwiftRolesReadError: LocalizedError, Equatable {
    case otherImage, otherAppImage, otherArchitecture

    var errorDescription: String? {
        switch self {
        case .otherImage: "This file does not hold the image the report describes."
        case .otherAppImage: "The main executable of this app is not the image the report describes. Choose the binary inside the app."
        case .otherArchitecture: "The report gives this image another architecture."
        }
    }
}

/// One read at a time, away from the main actor. The file is data: nothing in it is loaded or executed.
actor SwiftRolesWorker {
    func read(_ url: URL, for report: AuditReport) throws -> SwiftRolesRead {
        try Task.checkCancellation()
        let access = url.startAccessingSecurityScopedResource()
        defer { if access { url.stopAccessingSecurityScopedResource() } }
        guard let found = try SwiftMetadataFile.readWithFunctionMap(
            url, sliceSize: report.image.sliceSize, sliceSHA256: report.image.sliceSHA256
        ) else {
            // The only folder that is read is an app.
            let app = (try? url.resolvingSymlinksInPath().resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true
            throw app ? SwiftRolesReadError.otherAppImage : SwiftRolesReadError.otherImage
        }
        try Task.checkCancellation()
        do {
            return SwiftRolesRead(roles: try SwiftFunctionRoles(map: found.functions, metadata: found.metadata,
                                                                report: report), image: found.image)
        } catch SwiftFunctionRoles.Refusal.differentArchitecture {
            throw SwiftRolesReadError.otherArchitecture
        } catch {
            throw SwiftRolesReadError.otherImage
        }
    }
}

/// The line the overview shows when a read gives no roles.
func swiftRolesFailure(_ error: Error) -> String {
    if case SwiftMetadataFileError.invalidApp = error {
        return error.localizedDescription + " Choose the executable inside the app instead."
    }
    return error.localizedDescription
}
