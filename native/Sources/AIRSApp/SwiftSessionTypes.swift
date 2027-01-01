import Foundation
import AIRSCore

/// The documents of one open Swift file.
enum SwiftDocumentKind: Hashable, CaseIterable, Sendable {
    case types, functions, calls, views, data

    /// The word the page texts use for what is read.
    var noun: String {
        switch self {
        case .types: "types"
        case .functions: "function tables"
        case .calls: "calls"
        case .views: "views"
        case .data: "constants"
        }
    }
}

/// Where one document stands.
enum SwiftLoad<T: Sendable>: Sendable {
    case notRead
    case waiting
    case reading(SwiftReadProgress?)
    case read(T)
    case failed(String)
    case cancelled
    case unavailable(String)

    var value: T? {
        if case .read(let value) = self { value } else { nil }
    }
}

/// A place a link leads to.
enum SwiftRoute: Equatable, Sendable {
    /// A declaration of the Types page, by its full name.
    case type(String)
    /// A function, by its address.
    case function(UInt64)
    /// A root of the view tree, by the address of its type's descriptor.
    case view(UInt64)
    /// A static record, by its address.
    case record(UInt64)
}
