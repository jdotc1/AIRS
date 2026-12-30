// Fields of imported types. Compiled only, never run.

import AppKit
import CoreLocation
import Foundation

public struct Errors {
    var error: CLError
    var code: CLError.Code
    var cocoa: CocoaError?
    var url: URLError.Code
}

public struct Names {
    var key: NSAttributedString.Key
    var name: Notification.Name
    var mode: RunLoop.Mode?
    var options: NSString.CompareOptions
    var edge: NSRectEdge
    var mask: NSWindow.StyleMask
}

public struct Values {
    var decimal: Decimal
    var date: Date
    var url: URL?
    var transform: CGAffineTransform
    var time: UnsafeMutablePointer<tm>
    var file: UnsafeMutablePointer<FILE>?
    var rect: NSRect
    var raw: FILE
}

@objc public protocol Local {
    func go()
}

public struct Objects {
    var view: NSView?
    var array: NSMutableArray
    var cache: NSCache<NSString, NSNumber>
    var measurement: NSMeasurement
    var local: any Local
    var many: [any Local]
    var delegate: (any NSWindowDelegate)?
    var both: (any NSWindowDelegate & NSMenuDelegate)?
    var input: (NSView & NSTextInputClient)?
    var copying: any NSCopying & NSObjectProtocol
}

public final class References {
    weak var delegate: (any NSWindowDelegate)?
    weak var view: NSView?
    weak var both: (any NSWindowDelegate & NSMenuDelegate)?
    unowned var owner: NSWindow
    unowned var menu: (any NSMenuDelegate)
    unowned(unsafe) var window: NSWindow
    init(owner: NSWindow, menu: any NSMenuDelegate) {
        self.owner = owner
        self.menu = menu
        self.window = owner
    }
}

public struct Callbacks {
    var function: @convention(c) (Int32) -> Void
    var pointing: @convention(c) (UnsafeMutablePointer<tm>?, CGRect) -> CGFloat
    var block: @convention(block) (NSError?) -> Void
    var compare: @convention(block) (NSString, NSRange) -> ComparisonResult
}

public struct Generic<Element: NSCopying> {
    var element: Element
    var many: [any Local]
}

public protocol Mixed: AnyObject {
    associatedtype Delegate: Local
    var delegate: Delegate? { get }
}

extension CLError: @retroactive CustomStringConvertible {
    public var description: String { "location" }
}
