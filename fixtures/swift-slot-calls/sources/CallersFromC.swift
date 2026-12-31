// Generic functions that are entered only from inside, with types that come from C: the runtime keeps one metadata
// record of such a type for all images, so its value witnesses need not be those of this image.
import Plain

nonisolated(unsafe) var total = 0
@inline(never) func note(_ value: Int) { total &+= value }

struct Own { var name: String; var size: Int }

// One type from C.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func pairTwice<T>(_ x: T) -> (T, T) { (x, x) }

// A type from C and a struct of the image.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func mixedTwice<T>(_ x: T) -> (T, T) { (x, x) }

// A struct of the image alone.
@_semantics("optimize.sil.specialize.generic.never")
@inline(never) func ownTwice<T>(_ x: T) -> (T, T) { (x, x) }

@main struct Program {
    static func main() {
        let count = CommandLine.arguments.count
        let pair = PlainPair(first: count, second: 2)
        let span = PlainSpan(start: nil, count: count)
        let own = Own(name: String(count), size: count)
        note(pairTwice(pair).0.first)
        note(mixedTwice(span).1.count)
        note(mixedTwice(own).0.size)
        note(ownTwice(own).1.size)
        print(total)
    }
}
