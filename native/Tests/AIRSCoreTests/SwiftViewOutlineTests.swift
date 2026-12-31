import Foundation
import XCTest
@testable import AIRSCore

final class SwiftViewOutlineTests: XCTestCase {
    private func render(_ outline: SwiftViewOutline) -> String {
        outline.rows.map { row in
            var line = String(repeating: "  ", count: row.depth)
            if let role = row.role { line += "[\(role)] " }
            line += row.title
            for modifier in row.modifiers { line += " " + modifier.name + (modifier.isKnown ? "" : " (?)") }
            if let detail = row.detail { line += "  {\(detail)}" }
            return line
        }.joined(separator: "\n")
    }

    private func outline(_ text: String) -> String { render(SwiftViewOutline(text)) }

    private func ui(_ text: String) -> String { text.replacingOccurrences(of: "~", with: "SwiftUI.") }

    private func check(_ text: String, _ expected: String, file: StaticString = #filePath, line: UInt = #line) {
        XCTAssertEqual(outline(ui(text)), expected, file: file, line: line)
    }

    // MARK: The owned application, `fixtures/swift-runtime-metadata/sources/Views.swift`

    func testOutlinesOfTheOwnedViews() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        let image = try Data(contentsOf: root.appendingPathComponent("fixtures/swift-runtime-metadata/images/views.macho"))
        let document = try SwiftMetadataReader().read([UInt8](image))
        var bodies: [String: String] = [:]
        for record in document.associatedTypes {
            guard let conforming = record.conforming.text else { continue }
            for entry in record.types where entry.name == "Body" { bodies[conforming] = entry.type.text }
        }
        let expected = [
            "Views.Detail": """
            Views.Panel Views.Framed (?) .sheet(isPresented:onDismiss:content:)  {SwiftUI.TupleContent<Pack{SwiftUI.Text, SwiftUI.HStack<SwiftUI.TupleContent<Pack{SwiftUI.ForEach<Swift.Range<Swift.Int>, Swift.Int, SwiftUI.Text>, SwiftUI.Button<SwiftUI.Text>}>>}>}
              [.sheet] Views.Editor
            """,
            "Views.Editor": """
            VStack .onAppear or .onDisappear
              TextField
                [label] Text
              Button .buttonStyle(_:) (Views.Pressable)
                [label] Text
            """,
            // `.tag` is emitted into the application, so no symbol names it.
            "Views.Sidebar": """
            List .onPreferenceChange(Views.WidthKey)  {Swift.Int}
              ForEach  {over [Views.Item], by Swift.Int}
                Views.Row unnamed View modifier (Swift.Int) (?)
            """,
            "Views.Root": """
            NavigationSplitView .environment(_:) (Views.Catalog)
              [sidebar] Views.Sidebar
              [detail] Views.Detail
            """,
            "Views.Row": """
            HStack
              Text
              Spacer
              Views.Badge
            """,
            "Views.Badge": """
            if / else
              [if] Text
              [else] Image
            """,
            "Views.Gallery": """
            WindowGroup
              Views.Root
            """,
        ]
        for (view, text) in expected {
            let body = try XCTUnwrap(bodies[view], view)
            XCTAssertEqual(outline(body), text, view)
        }
        let detail = SwiftViewOutline(try XCTUnwrap(bodies["Views.Detail"])).rows
        XCTAssertEqual(detail.map(\.id), [0, 1])
        XCTAssertEqual(detail.map(\.typeName), ["Views.Panel", "Views.Editor"])
    }

    // MARK: Rules

    func testModifiersFromTheirTypes() {
        check("~ModifiedContent<~ModifiedContent<~Text, ~_PaddingLayout>, ~_OpacityEffect>", "Text .padding .opacity")
        check("~ModifiedContent<~Text, ~_OverlayModifier<~Image>>", "Text .overlay\n  [.overlay] Image")
        check("~ModifiedContent<~Text, ~_PreferenceWritingModifier<Views.WidthKey>>", "Text .preference(Views.WidthKey)")
        check("~ModifiedContent<~Text, ~_TraitWritingModifier<~OnDeleteTraitKey>>", "Text .onDelete")
        check("~ModifiedContent<~Text, Views.Framed>", "Text Views.Framed (?)")
        check("~ModifiedContent<~Text, ~_NewModifier<Swift.Int>>", "Text _NewModifier(Swift.Int) (?)")
        check("~ModifiedContent<~Text, ~_EnvironmentKeyTransformModifier<Swift.Bool>>",
              "Text .disabled or .transformEnvironment")
        check("SwiftUICore.ModifiedContent<SwiftUICore.Text, SwiftUICore._PaddingLayout>", "Text .padding")
        let modifier = SwiftViewOutline(ui("~ModifiedContent<~Text, ~_PaddingLayout>")).rows.first?.modifiers.first
        XCTAssertEqual(modifier?.typeText, "SwiftUI._PaddingLayout")
    }

    func testGroupsAndBothSpellingsOfTuples() {
        for tuple in ["~TupleView<(~Text, ~Image)>", "~TupleContent<Pack{~Text, ~Image}>"] {
            check(tuple, "Text\nImage")
            check("~VStack<\(tuple)>", "VStack\n  Text\n  Image")
            check("~ModifiedContent<\(tuple), ~_PaddingLayout>", "Group of 2 .padding\n  Text\n  Image")
            check("~_ConditionalContent<\(tuple), ~Spacer>", "if / else\n  [if] Text\n  [if] Image\n  [else] Spacer")
        }
    }

    func testConditions() {
        check("~_ConditionalContent<~Text, ~Image>", "if / else\n  [if] Text\n  [else] Image")
        check("~_ConditionalContent<~_ConditionalContent<~Text, ~Image>, ~Spacer>", "one of 3\n  [branch 1] Text\n  [branch 2] Image\n  [branch 3] Spacer")
        check("~_ConditionalContent<~_ConditionalContent<~Text, ~Image>, ~_ConditionalContent<~Spacer, ~Divider>>",
              "one of 4\n  [branch 1] Text\n  [branch 2] Image\n  [branch 3] Spacer\n  [branch 4] Divider")
        check("~Text?", "if\n  Text")
        check("~VStack<Views.Badge?>", "VStack\n  if\n    Views.Badge")
    }

    /// The document writes an optional opaque type as `(…)?`: parentheses around one type are that type.
    func testAnOptionalInParenthesesIsReadAsItsType() {
        let help = "<<opaque return type of $s7SwiftUI4ViewPAAE4helpyQrAA4TextVFQOMQ>>.0"
        check("~VStack<(\(help)<~Text>)?>", "VStack\n  if\n    Text .help(_:)")
        check("(\(help)<~Text>)", "Text .help(_:)")
        check("~ModifiedContent<(~Text), (~_PaddingLayout)>", "Text .padding")
        check("~_ConditionalContent<(~_ConditionalContent<~Text, ~Image>), ~Spacer>",
              "one of 3\n  [branch 1] Text\n  [branch 2] Image\n  [branch 3] Spacer")
        check("~Section<~Text, Views.Row, (~EmptyView)>", "Section\n  [parent] Text\n  [content] Views.Row")
        check("<<opaque return type of $s7SwiftUI4ViewPAAE9inspectoryQrqd__AaBRd__lFQOMQ>>.0<~Text, (~Image)?>",
              "Text .inspector(_:)\n  [.inspector] if\n    Image")
        let card = "<<opaque return type of $s7SwiftUI4ViewP5MyKitE4cardyQrqd__AaBRd__lFQOMQ>>.0"
        check(card + "<~Text, (~Image)?>", "Text MyKit.card(_:)\n  [.card] if\n    Image")
    }

    /// Views that are shown together in one of several cases keep the number of the case.
    func testViewsOfOneCaseStayTogether() {
        check("~_ConditionalContent<~_ConditionalContent<~TupleContent<Pack{~Text, ~ProgressView}>, "
              + "~TupleContent<Pack{~Image, ~Spacer}>>, ~Divider>",
              "one of 3\n  [branch 1] Text\n  [branch 1] ProgressView\n  [branch 2] Image\n  [branch 2] Spacer\n  [branch 3] Divider")
    }

    /// `$s7SwiftUI4ViewP3KitE…` is a function of the module `Kit`: SwiftUI's declarations say nothing about it.
    func testFunctionsOfAnotherModuleKeepTheirViews() {
        let help = "<<opaque return type of $s7SwiftUI4ViewP3KitE4helpyQrqd__AaBRd__lFQOMQ>>.0"
        let overlay = "<<opaque return type of $s7SwiftUI4ViewP3KitE7overlay_20ignoresSafeAreaEdgesQrqd___SitAaBRd__lFQOMQ>>.0"
        check("\(help)<\(overlay)<~Text, ~Image>, ~Spacer>",
              "Text Kit.overlay(_:ignoresSafeAreaEdges:) Kit.help(_:)\n  [.overlay] Image\n  [.help] Spacer")
        // An extension with a requirement names its module before the requirement.
        let pinned = "<<opaque return type of $s7SwiftUI4ViewP3KitSQRzrlE6pinnedyQrqd__AaBRd__lFQOMQ>>.0"
        check(pinned + "<~Text, ~Image>", "Text Kit.pinned(_:)\n  [.pinned] Image")
        // A function of a type, which has no receiver to be written under.
        check("<<opaque return type of $s7SwiftUI4TextV3KitE08framedByD0QryFQOMQ>>.0", "Text.framedByKit() from Kit")
        func module(_ symbol: String) -> String? { SwiftOpaqueFunctionName.parse(symbol)?.declaringModule }
        let kits = "<<opaque return type of $s7SwiftUI4ViewP3KitE4helpyQrqd__AaBRd__lFQOMQ>>.0<Swift.Int>"
        XCTAssertEqual(SwiftNameStyle.text(kits, index: .init(), scope: .init(choice: .short, module: "Main")),
                       "<<opaque return type of SwiftUI.View.help(_:) from Kit>>.0<Int>")
        XCTAssertEqual(module("$s7SwiftUI4ViewP3KitE4helpyQrqd__AaBRd__lFQOMQ"), "Kit")
        XCTAssertEqual(module("$s7SwiftUI4ViewP3KitSQRzrlE6pinnedyQrqd__AaBRd__lFQOMQ"), "Kit")
        XCTAssertEqual(module("$s7SwiftUI4ViewPAAE4helpyQrAA4TextVFQOMQ"), "SwiftUI")
        XCTAssertEqual(module("$s4Demo4makeQryFQOMQ"), "Demo")
    }

    /// An argument is a row or it is named: nothing disappears.
    func testEveryArgumentIsShownOrNamed() throws {
        check("<<opaque return type of $s7SwiftUI4ViewPAAE11buttonStyleyQrqd__AA06ButtonE0Rd__lFQOMQ>>.0<~Text, Views.Pressable>",
              "Text .buttonStyle(_:) (Views.Pressable)")
        check("~ModifiedContent<~Text, ~_NewModifier<Swift.Int>>", "Text _NewModifier(Swift.Int) (?)")
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        let image = try Data(contentsOf: root.appendingPathComponent("fixtures/swift-runtime-metadata/images/views.macho"))
        let interface = SwiftInterface(try SwiftMetadataReader().read([UInt8](image)))
        // `Views.Editor` conforms to `View` in this image, `Views.Item` does not.
        let popover = ui("<<opaque return type in (extension in SwiftUI):SwiftUI.View>>.0<~Text, Views.Editor, Views.Item?>")
        XCTAssertEqual(render(interface.outline(of: popover)),
                       "Text unnamed View modifier (Views.Item?) (?)\n  [argument] Views.Editor")
    }

    func testOnlyABooleanCanBeDisabled() {
        check("~ModifiedContent<~Text, ~_EnvironmentKeyTransformModifier<CoreGraphics.CGFloat>>",
              "Text .transformEnvironment(CoreGraphics.CGFloat)")
        check("~ModifiedContent<~Text, ~_EnvironmentKeyTransformModifier<Swift.Int?>>",
              "Text .transformEnvironment(Swift.Int?)")
        check("~ModifiedContent<~Text, ~_EnvironmentKeyTransformModifier<App.Bool>>", "Text .transformEnvironment(App.Bool)")
        // `transformEnvironment` can change a Boolean too, so both stay.
        check("~ModifiedContent<~Text, ~_EnvironmentKeyTransformModifier<Swift.Bool>>", "Text .disabled or .transformEnvironment")
    }

    func testLongTextsAreCutAsDeclarationsAre() {
        let name = "M." + String(repeating: "n", count: 1_000)
        let titled = SwiftViewOutline(name).rows.first
        XCTAssertEqual(titled?.title, String(name.prefix(400)) + " … // 1002 characters")
        XCTAssertEqual(titled?.typeName, name) // the link still finds the type
        let detailed = SwiftViewOutline("M.V<\(name)>").rows.first
        XCTAssertEqual(detailed?.detail, String(name.prefix(400)) + " … // 1002 characters")
        let padded = String(repeating: ui("~ModifiedContent<"), count: 300) + ui("~Text")
            + String(repeating: ui(", ~_PaddingLayout>"), count: 300)
        let modifiers = SwiftViewOutline(padded).rows.first?.modifiers ?? []
        let joined = modifiers.map(\.name).joined(separator: "  ")
        XCTAssertTrue(joined.hasPrefix(".padding  .padding  "), joined)
        XCTAssertTrue(joined.hasSuffix(" … // 2998 characters"), joined) // 300 of them were read
        XCTAssertLessThan(joined.count, 430)
        let long = SwiftViewOutline(ui("~ModifiedContent<~Text, \(name)>")).rows.first?.modifiers.first
        XCTAssertEqual(long?.name, String(name.prefix(400)) + " … // 1002 characters")
        XCTAssertEqual(long?.typeText, String(name.prefix(400)) + " … // 1002 characters")
        let role = SwiftViewOutline(ui("Views.Split<~Text, ~Image>")) { _ in
            [.init(name: String(repeating: "r", count: 500), holdsViews: true), .init(name: "B", holdsViews: true)]
        }.rows.dropFirst().first?.role
        XCTAssertEqual(role, String(repeating: "r", count: 400) + " … // 500 characters")
    }

    func testContainersAndOtherTypes() {
        check("~NavigationLink<~Text, Views.Badge>", "NavigationLink\n  [label] Text\n  [destination] Views.Badge")
        check("~Section<~Text, Views.Row, ~EmptyView>", "Section\n  [parent] Text\n  [content] Views.Row")
        check("~ForEach<[Views.Item], Swift.Int, Views.Row>", "ForEach  {over [Views.Item], by Swift.Int}\n  Views.Row")
        check("~_VariadicView.Tree<~_HStackLayout, ~Text>", "HStack\n  Text")
        check("~_VariadicView.Tree<~_ZStackLayout, ~Text>", "ZStack\n  Text")
        check("Views.Panel<~Text>", "Views.Panel  {SwiftUI.Text}")
        check("Kit.Outer<Swift.Int>.Inner", "Kit.Outer.Inner  {Swift.Int}")
        check("~AnyView", "AnyView  {type erased; its content is not recorded}")
        check("Views.VStack<~Text>", "Views.VStack  {SwiftUI.Text}")
    }

    /// What the generic signature of a type of the image adds.
    func testViewsGivenToOtherTypes() {
        let signatures: [String: [SwiftViewOutline.Parameter]] = [
            "Views.Panel": [.init(name: "A", holdsViews: true)],
            "Views.Split": [.init(name: "A", holdsViews: true), .init(name: "B", holdsViews: false), .init(name: "C", holdsViews: true)],
            "Views.Stack": [.init(name: "A", holdsViews: true)],
            "Views.Plain": [.init(name: "A", holdsViews: false)],
        ]
        func shown(_ text: String) -> String { render(SwiftViewOutline(ui(text)) { signatures[$0] }) }
        XCTAssertEqual(shown("Views.Panel<~TupleContent<Pack{~Text, ~Image}>>"), "Views.Panel\n  Text\n  Image")
        XCTAssertEqual(shown("Views.Panel<~EmptyView>"), "Views.Panel")
        XCTAssertEqual(shown("Views.Split<~Text, Swift.Int, Views.Panel<~Image>>"),
                       "Views.Split  {Swift.Int}\n  [A] Text\n  [C] Views.Panel\n    Image")
        XCTAssertEqual(shown("Views.Stack<Pack{~Text, ~Image}>"), "Views.Stack\n  Text\n  Image")
        XCTAssertEqual(shown("Views.Plain<~Text>"), "Views.Plain  {SwiftUI.Text}")
        // A number of arguments that the signature does not have is not divided.
        XCTAssertEqual(shown("Views.Panel<~Text, ~Image>"), "Views.Panel  {SwiftUI.Text, SwiftUI.Image}")
        XCTAssertEqual(shown("~ModifiedContent<~Text, Views.Panel<~Image>>"), "Text Views.Panel (?)\n  [Views.Panel] Image")
        // A name of SwiftUI is never looked up.
        XCTAssertEqual(render(SwiftViewOutline(ui("~Unknown<~Text>")) { _ in [.init(name: "A", holdsViews: true)] }),
                       "Unknown  {SwiftUI.Text}")
    }

    func testTheInterfaceKnowsItsOwnContainers() throws {
        let root = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().deletingLastPathComponent()
        let image = try Data(contentsOf: root.appendingPathComponent("fixtures/swift-runtime-metadata/images/views.macho"))
        let interface = SwiftInterface(try SwiftMetadataReader().read([UInt8](image)))
        let entry = try XCTUnwrap(interface.entry(named: "Views.Detail"))
        let outline = interface.outline(of: try XCTUnwrap(entry.bodies.first?.type.text))
        XCTAssertEqual(render(outline), """
            Views.Panel Views.Framed (?) .sheet(isPresented:onDismiss:content:)
              Text
              HStack
                ForEach  {over Swift.Range<Swift.Int>, by Swift.Int}
                  Text
                Button
                  [label] Text
              [.sheet] Views.Editor
            """)
        func short(_ text: String) -> String { interface.outlineText(text, of: entry, names: .short) }
        XCTAssertEqual(short("Views.Panel"), "Panel")
        XCTAssertEqual(short("over Swift.Range<Swift.Int>, by Swift.Int"), "over Range<Int>, by Int")
        XCTAssertEqual(short(".environment(SwiftUI.Font?)"), ".environment(Font?)")
        XCTAssertEqual(short("Charts.Mark"), "Charts.Mark")
        // Short names keep the module of another image's function and the mark of a cut text.
        XCTAssertEqual(short("Kit.help(_:) (Views.Badge) … // 2998 characters"),
                       "Kit.help(_:) (Badge) … // 2998 characters")
        for text in ["Views.Panel", "over Swift.Range<Swift.Int>, by Swift.Int"] {
            XCTAssertEqual(interface.outlineText(text, of: entry, names: .full), text)
        }
        let declaration = interface.declaration(of: entry, names: .short, longestType: nil).text
        XCTAssertTrue(declaration.contains("<<opaque return type of SwiftUI.View.sheet(isPresented:onDismiss:content:)>>.0<"), declaration)
        XCTAssertFalse(declaration.contains("$s"), declaration)
        XCTAssertTrue(interface.declaration(of: entry, names: .full, longestType: nil).text.contains("<<opaque return type of $s7SwiftUI4ViewPAAE5sheet"))
    }

    func testModifiersFromCalls() {
        let sheet = "<<opaque return type of $s7SwiftUI4ViewPAAE5sheet11isPresented9onDismiss7contentQrAA7BindingVySbG_yycSg"
            + "qd__yctAaBRd__lFQOMQ>>.0"
        check(sheet + "<~Text, Views.Editor>", "Text .sheet(isPresented:onDismiss:content:)\n  [.sheet] Views.Editor")
        // A style is not a view, although it is the only further argument.
        check("<<opaque return type of $s7SwiftUI4ViewPAAE11buttonStyleyQrqd__AA06ButtonE0Rd__lFQOMQ>>.0<~Text, Views.Pressable>",
              "Text .buttonStyle(_:) (Views.Pressable)")
        // No declaration to go by: a view of SwiftUI is shown, a type of the application is not.
        let card = "<<opaque return type of $s7SwiftUI4ViewP5MyKitE4cardyQrqd__AaBRd__lFQOMQ>>.0"
        check(card + "<~Text, ~Image>", "Text MyKit.card(_:)\n  [.card] Image")
        check(card + "<~Text, Views.Badge>", "Text MyKit.card(_:) (Views.Badge)")
        check("<<opaque return type in Views.Detail>>.0<Swift.Int>", "Views.Detail  {Swift.Int}")
        check("<<opaque return type in (extension in SwiftUI):SwiftUI.View>>.0<~Text>", "Text unnamed View modifier (?)")
    }

    func testTypesDeeperThanOnePassOfTheParserAreRead() {
        let text = String(repeating: ui("~ModifiedContent<"), count: 300) + ui("~Text")
            + String(repeating: ui(", ~_PaddingLayout>"), count: 300)
        let rows = SwiftViewOutline(text).rows
        XCTAssertEqual(rows.map(\.title), ["Text"])
        // 300 modifiers of eight characters with two spaces between them.
        XCTAssertEqual(rows.first?.modifiers.last?.name.hasSuffix(" … // 2998 characters"), true)
    }

    func testRowsAreBounded() {
        let text = ui("~TupleView<(") + Array(repeating: ui("~Text"), count: 20_005).joined(separator: ", ") + ")>"
        let rows = SwiftViewOutline(text).rows
        XCTAssertEqual(rows.count, 20_001)
        XCTAssertEqual(rows.last?.title, "…")
    }

    func testHostileTextsEndQuickly() {
        func nest(_ open: String, _ close: String, _ count: Int, _ core: String = "Swift.Int") -> String {
            String(repeating: open, count: count) + core + String(repeating: close, count: count)
        }
        let texts = [
            String(repeating: "A<", count: 500_000),
            String(repeating: ">", count: 1_000_000),
            "Swift.Int" + String(repeating: "?", count: 1_000_000),
            String(repeating: "«", count: 500_000),
            String(repeating: "<<opaque return type >>", count: 40_000),
            String(repeating: "(extension in x)", count: 60_000),
            nest("SwiftUI.ModifiedContent<", ", SwiftUI._PaddingLayout>", 5_000),
            nest("SwiftUI.VStack<", ">", 5_000),
            nest("[", "]", 5_000),
            nest("(", ") -> Swift.Int", 5_000),
            nest("SwiftUI.ModifiedContent<SwiftUI.Text, SwiftUI._OverlayModifier<", ">>", 16_000),
            nest("<<opaque return type in (extension in SwiftUI):SwiftUI.View>>.0<", ">", 16_000),
        ]
        // Threads of the application have 512 KB.
        let done = DispatchSemaphore(value: 0)
        let thread = Thread {
            for text in texts {
                let rows = SwiftViewOutline(text).rows
                XCTAssertFalse(rows.isEmpty)
                XCTAssertLessThanOrEqual(rows.count, 20_001)
            }
            done.signal()
        }
        thread.stackSize = 512 * 1024
        thread.start()
        XCTAssertEqual(done.wait(timeout: .now() + 60), .success)
        XCTAssertTrue(SwiftViewOutline("").rows.isEmpty)
    }
}
