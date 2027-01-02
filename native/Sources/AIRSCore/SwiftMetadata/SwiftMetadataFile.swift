import CryptoKit
import Darwin
import Foundation

/// One slice of a Mach-O file. A thin file is one slice at offset zero.
public struct SwiftMetadataSlice: Equatable, Sendable {
    /// "arm64", "arm64e", "x86_64", or "cpu-<type>-<subtype>" with both numbers in decimal.
    public let architecture: String
    public let offset: UInt64
    public let size: UInt64
}

public enum SwiftMetadataFileError: Error, LocalizedError, Equatable, Sendable {
    case cannotOpen(String)
    case brokenLink
    case folder
    case notRegularFile
    case notMachO
    case invalidUniversal(String)
    case invalidApp(String)
    case noARM64Slice
    case architectureRequired
    case missingArchitecture(String)
    case sliceTooLarge
    case unreadable
    case changed

    public var errorDescription: String? {
        switch self {
        case .cannotOpen(let reason): "The input cannot be opened: \(reason)."
        case .brokenLink: "The input is a symbolic link that leads to no file."
        case .folder: "The input is a folder that is not an app; choose a Mach-O file or an .app."
        case .notRegularFile: "The input is not a regular file."
        case .notMachO: "The input is not a Mach-O file."
        case .invalidUniversal(let reason): "The input is not a readable Mach-O file: \(reason)"
        case .invalidApp(let reason): "The app cannot be read: \(reason)"
        case .noARM64Slice: "The file has no ARM64 slice."
        case .architectureRequired: "The file has more than one ARM64 slice, so choose arm64 or arm64e."
        case .missingArchitecture(let name): "The file has no ARM64 slice named \(name)."
        case .sliceTooLarge: "The ARM64 slice is larger than 512 MiB."
        case .unreadable: "The input could not be read."
        case .changed: "The file changed while it was read."
        }
    }
}

/// Opens one Mach-O file, or the principal executable of an app, and hands one
/// ARM64 slice to the Swift readers. Input bytes are data: nothing is loaded
/// or executed.
public enum SwiftMetadataFile {
    static let maximumSliceBytes: UInt64 = 536_870_912

    /// The slices of a regular file, or of the principal executable of an app.
    public static func slices(at url: URL) throws -> [SwiftMetadataSlice] {
        try withImage(url) { fd, size, _ in try enumerate(fd, size: size) }
    }

    /// One ARM64 slice, read as data. `architecture` is needed only when a file has both arm64 and arm64e.
    public static func read(_ url: URL, architecture: String? = nil) throws -> (document: SwiftMetadataDocument, slice: SwiftMetadataSlice, image: URL) {
        try read(url, architecture: architecture, afterReading: {})
    }

    /// `afterReading` runs while the descriptor is still open, before the file is checked again.
    static func read(_ url: URL, architecture: String?, afterReading: () throws -> Void) throws -> (document: SwiftMetadataDocument, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: afterReading)
        return (try SwiftMetadataReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// The metadata document and the function map of one ARM64 slice, from one pass over the bytes.
    public static func readWithFunctionMap(_ url: URL, architecture: String? = nil) throws -> (metadata: SwiftMetadataDocument, functions: SwiftFunctionMap, slice: SwiftMetadataSlice, image: URL) {
        try readWithFunctionMap(url, architecture: architecture, afterReading: {})
    }

    static func readWithFunctionMap(_ url: URL, architecture: String?, afterReading: () throws -> Void) throws -> (metadata: SwiftMetadataDocument, functions: SwiftFunctionMap, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: afterReading)
        let read = try SwiftFunctionMapReader().readWithMetadata(loaded.bytes)
        return (read.metadata, read.functions, loaded.slice, loaded.image)
    }

    /// The static data document of one ARM64 slice.
    public static func readStaticData(_ url: URL, architecture: String? = nil) throws -> (data: SwiftStaticData, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: {})
        return (try SwiftStaticDataReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// The dispatch slot document of one ARM64 slice.
    public static func readDispatchSlots(_ url: URL, architecture: String? = nil) throws -> (slots: SwiftDispatchSlots, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: {})
        return (try SwiftDispatchSlotsReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// The view tree document of one ARM64 slice.
    public static func readViewTrees(_ url: URL, architecture: String? = nil) throws -> (trees: SwiftViewTrees, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: {})
        return (try SwiftViewTreesReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// The slot call document of one ARM64 slice.
    public static func readSlotCalls(_ url: URL, architecture: String? = nil) throws -> (calls: SwiftSlotCalls, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: {})
        return (try SwiftSlotCallsReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// The parameter call document of one ARM64 slice.
    public static func readParameterCalls(_ url: URL, architecture: String? = nil) throws -> (calls: SwiftParameterCalls, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture, afterReading: {})
        return (try SwiftParameterCallsReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// A regular file of declarations may accompany the image. Open it once, without following a final link.
    public static func readWitnessEntries(_ url: URL, architecture: String? = nil, declarations: URL? = nil) throws
        -> (witnesses: SwiftWitnessEntries, slice: SwiftMetadataSlice, image: URL) {
        let supplied = try declarations.map { file -> [UInt8] in
            guard file.isFileURL else { throw SWDeclarations.invalid }
            let fd = Darwin.open(file.path, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW)
            guard fd >= 0 else { throw SwiftMetadataFileError.cannotOpen(String(cString: strerror(errno))) }
            defer { Darwin.close(fd) }
            let info = try status(fd)
            guard info.st_mode & S_IFMT == S_IFREG, info.st_size >= 0,
                  info.st_size <= SWDeclarations.maximumBytes else { throw SWDeclarations.invalid }
            return try unchanged(fd, since: info) { try contents(fd, offset: 0, count: Int(info.st_size)) }
        }
        let loaded = try load(url, architecture: architecture)
        let document = try SwiftWitnessEntriesReader().read(loaded.bytes, declarations: supplied)
        return (document, loaded.slice, loaded.image)
    }

    /// Register preservation and input evidence for the selected ARM64 slice.
    public static func readFunctionRegisters(_ url: URL, architecture: String? = nil) throws
        -> (registers: SwiftFunctionRegisters, slice: SwiftMetadataSlice, image: URL) {
        let loaded = try load(url, architecture: architecture)
        return (try SwiftFunctionRegistersReader().read(loaded.bytes), loaded.slice, loaded.image)
    }

    /// Both documents of the ARM64 slice that has this size and SHA-256, or nil when no slice has both.
    /// The name of an architecture does not decide: two ARM64 subtypes are both called `arm64`.
    public static func readWithFunctionMap(_ url: URL, sliceSize: UInt64, sliceSHA256: String) throws -> (metadata: SwiftMetadataDocument, functions: SwiftFunctionMap, slice: SwiftMetadataSlice, image: URL)? {
        let loaded: (bytes: [UInt8], slice: SwiftMetadataSlice, image: URL)? = try withImage(url) { fd, size, image in
            for slice in try enumerate(fd, size: size)
            where (slice.architecture == "arm64" || slice.architecture == "arm64e") && slice.size == sliceSize {
                guard slice.size <= maximumSliceBytes else { throw SwiftMetadataFileError.sliceTooLarge }
                let bytes = try contents(fd, offset: slice.offset, count: Int(slice.size))
                guard SHA256.hash(data: bytes).map({ String(format: "%02x", $0) }).joined() == sliceSHA256 else { continue }
                return (bytes: bytes, slice: slice, image: image)
            }
            return nil
        }
        guard let loaded else { return nil }
        let read = try SwiftFunctionMapReader().readWithMetadata(loaded.bytes)
        return (read.metadata, read.functions, loaded.slice, loaded.image)
    }

    /// The bytes of one ARM64 slice, read once, for a caller that hands them to several readers.
    public static func load(_ url: URL, architecture: String? = nil) throws -> SwiftImageSlice {
        try load(url, architecture: architecture, afterReading: {})
    }

    /// Opens the input, selects the slice and reads its bytes.
    private static func load(_ url: URL, architecture: String?, afterReading: () throws -> Void) throws -> SwiftImageSlice {
        try withImage(url) { fd, size, image in
            let slice = try choose(architecture, from: enumerate(fd, size: size))
            guard slice.size <= maximumSliceBytes else { throw SwiftMetadataFileError.sliceTooLarge }
            let bytes = try contents(fd, offset: slice.offset, count: Int(slice.size))
            try afterReading()
            return SwiftImageSlice(bytes: bytes, slice: slice, image: image)
        }
    }

    /// Opens the file once, read-only. A link is resolved first; the last path
    /// component of the resolved path is not followed.
    private static func withImage<T>(_ url: URL, _ body: (Int32, UInt64, URL) throws -> T) throws -> T {
        guard url.isFileURL else { throw SwiftMetadataFileError.cannotOpen("it is not a local file") }
        let resolved = url.resolvingSymlinksInPath().standardizedFileURL
        // O_NONBLOCK keeps a pipe from waiting for a writer before it can be refused.
        let fd = Darwin.open(resolved.path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK)
        guard fd >= 0 else {
            switch errno {
            case ELOOP: throw SwiftMetadataFileError.brokenLink
            case EOPNOTSUPP: throw SwiftMetadataFileError.notRegularFile
            default: throw SwiftMetadataFileError.cannotOpen(String(cString: strerror(errno)))
            }
        }
        defer { Darwin.close(fd) }
        let info = try status(fd)
        switch info.st_mode & S_IFMT {
        case S_IFREG:
            return try unchanged(fd, since: info) { try body(fd, UInt64(info.st_size), resolved) }
        case S_IFDIR where resolved.pathExtension.lowercased() == "app":
            return try withPrincipalExecutable(resolved, body)
        case S_IFDIR:
            throw SwiftMetadataFileError.folder
        default:
            throw SwiftMetadataFileError.notRegularFile
        }
    }

    private static func withPrincipalExecutable<T>(_ app: URL, _ body: (Int32, UInt64, URL) throws -> T) throws -> T {
        let discovery: BundleDiscoveryResult
        do { discovery = try BundleDiscovery().discover(app) }
        catch ReportError.invalidContents(let reason) { throw SwiftMetadataFileError.invalidApp(reason) }
        catch { throw SwiftMetadataFileError.invalidApp("Contents/Info.plist could not be read.") }
        // Discovery marks the image that CFBundleExecutable names, as ComponentMetadataReader relies on.
        guard let provenance = discovery.entries.first(where: { $0.selectable && $0.message.contains("Principal executable") })?.provenance else {
            if discovery.entries.contains(where: { $0.state == "principal_unresolved" }) {
                throw SwiftMetadataFileError.invalidApp("Contents/Info.plist names no principal executable.")
            }
            throw SwiftMetadataFileError.invalidApp("The principal executable is missing, is a link, cannot be read or is not a Mach-O file in Contents/MacOS.")
        }
        let image = provenance.bundle.appendingPathComponent(provenance.relativePath)
        do {
            return try BundleDiscovery.withValidatedImage(provenance, input: image) { fd in
                let info = try status(fd)
                return try unchanged(fd, since: info) { try body(fd, UInt64(info.st_size), image) }
            }
        }
        catch let error as SwiftMetadataFileError { throw error }
        catch { throw SwiftMetadataFileError.changed }
    }

    private static func enumerate(_ fd: Int32, size: UInt64) throws -> [SwiftMetadataSlice] {
        guard size >= 8 else { throw SwiftMetadataFileError.notMachO }
        let table: [ComponentMetadataReader.Slice]?
        do {
            var reader = ComponentMetadataReader()
            table = try reader.readUniversalTable(fileDescriptor: fd, fileSize: size)
        } catch ReportError.invalidContents(let reason) { throw SwiftMetadataFileError.invalidUniversal(reason) }
        guard let table else {
            guard let own = try processor(fd, offset: 0, size: size) else { throw SwiftMetadataFileError.notMachO }
            return [.init(architecture: name(cpu: own.cpu, subtype: own.subtype), offset: 0, size: size)]
        }
        return try table.map { slice in
            let named = name(cpu: slice.cpu, subtype: slice.subtype)
            // The reader goes by the slice's own header, so the table must not call it something else.
            if slice.cpu == 0x0100_000c {
                guard let own = try processor(fd, offset: slice.offset, size: slice.size), name(cpu: own.cpu, subtype: own.subtype) == named else {
                    throw SwiftMetadataFileError.invalidUniversal("Universal and thin architecture declarations disagree.")
                }
            }
            return .init(architecture: named, offset: slice.offset, size: slice.size)
        }
    }

    /// The CPU fields of a thin Mach-O header; nil for other bytes. The reader judges everything after them.
    private static func processor(_ fd: Int32, offset: UInt64, size: UInt64) throws -> (cpu: UInt32, subtype: UInt32)? {
        guard size >= 28 else { return nil }
        let header = try contents(fd, offset: offset, count: 12), little: Bool, wide: Bool
        switch [UInt8](header[0..<4]) {
        case [0xcf, 0xfa, 0xed, 0xfe]: (little, wide) = (true, true)
        case [0xce, 0xfa, 0xed, 0xfe]: (little, wide) = (true, false)
        case [0xfe, 0xed, 0xfa, 0xcf]: (little, wide) = (false, true)
        case [0xfe, 0xed, 0xfa, 0xce]: (little, wide) = (false, false)
        default: return nil
        }
        guard !wide || size >= 32 else { return nil }
        func number(_ start: Int) -> UInt32 { (0..<4).reduce(0) { $0 | UInt32(header[start + $1]) << UInt32((little ? $1 : 3 - $1) * 8) } }
        return (number(4), number(8))
    }

    /// The high subtype byte holds capability bits, which do not change the architecture.
    private static func name(cpu: UInt32, subtype: UInt32) -> String {
        switch (cpu, subtype & 0x00ff_ffff) {
        case (0x0100_000c, 2): "arm64e"
        case (0x0100_000c, _): "arm64"
        case (0x0100_0007, 3): "x86_64"
        default: "cpu-\(cpu)-\(subtype & 0x00ff_ffff)"
        }
    }

    private static func choose(_ architecture: String?, from slices: [SwiftMetadataSlice]) throws -> SwiftMetadataSlice {
        let arm = slices.filter { $0.architecture == "arm64" || $0.architecture == "arm64e" }
        guard let first = arm.first else { throw SwiftMetadataFileError.noARM64Slice }
        guard let architecture else {
            guard arm.count == 1 else { throw SwiftMetadataFileError.architectureRequired }
            return first
        }
        let named = arm.filter { $0.architecture == architecture }
        guard let chosen = named.first else { throw SwiftMetadataFileError.missingArchitecture(architecture) }
        guard named.count == 1 else { throw SwiftMetadataFileError.architectureRequired }
        return chosen
    }

    private static func contents(_ fd: Int32, offset: UInt64, count: Int) throws -> [UInt8] {
        try [UInt8](unsafeUninitializedCapacity: count) { buffer, initialized in
            initialized = 0
            while initialized < count, let base = buffer.baseAddress {
                let amount = Darwin.pread(fd, base + initialized, count - initialized, off_t(offset) + off_t(initialized))
                if amount < 0, errno == EINTR { continue }
                guard amount >= 0 else { throw SwiftMetadataFileError.unreadable }
                // The range lay inside the file when it was opened.
                guard amount > 0 else { throw SwiftMetadataFileError.changed }
                initialized += amount
            }
        }
    }

    private static func status(_ fd: Int32) throws -> stat {
        var info = stat()
        guard Darwin.fstat(fd, &info) == 0 else { throw SwiftMetadataFileError.unreadable }
        return info
    }

    private static func unchanged<T>(_ fd: Int32, since before: stat, _ body: () throws -> T) throws -> T {
        let result = try body()
        let after = try status(fd)
        guard before.st_dev == after.st_dev, before.st_ino == after.st_ino, before.st_size == after.st_size,
              before.st_mtimespec.tv_sec == after.st_mtimespec.tv_sec,
              before.st_mtimespec.tv_nsec == after.st_mtimespec.tv_nsec else { throw SwiftMetadataFileError.changed }
        return result
    }
}
