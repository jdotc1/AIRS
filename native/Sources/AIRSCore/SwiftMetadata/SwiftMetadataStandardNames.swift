import Foundation

enum SMStandardNames {
    private static func table(_ text: String, prefix: String = "") -> [String: String] {
        var result: [String: String] = [:]
        for entry in text.split(separator: " ") {
            let pair = entry.split(separator: "=")
            if pair.count == 2 { result[prefix + pair[0]] = String(pair[1]) }
        }
        return result
    }

    static let types = table("""
        A=AutoreleasingUnsafeMutablePointer D=Dictionary I=DefaultIndices J=Character N=ClosedRange O=ObjectIdentifier \
        P=UnsafePointer R=UnsafeBufferPointer S=String V=UnsafeRawPointer W=UnsafeRawBufferPointer a=Array b=Bool \
        d=Double f=Float h=Set i=Int n=Range p=UnsafeMutablePointer q=Optional r=UnsafeMutableBufferPointer \
        s=Substring u=UInt v=UnsafeMutableRawPointer w=UnsafeMutableRawBufferPointer
        """).merging(table("""
        C=CheckedContinuation E=CancellationError G=TaskGroup J=UnownedJob M=MainActor P=TaskPriority S=AsyncStream \
        T=Task c=UnsafeContinuation e=UnownedSerialExecutor g=ThrowingTaskGroup s=AsyncThrowingStream \
        t=UnsafeCurrentTask
        """, prefix: "c")) { first, _ in first }

    static let protocols = table("""
        B=BinaryFloatingPoint E=Encodable F=FloatingPoint G=RandomNumberGenerator H=Hashable K=BidirectionalCollection \
        L=Comparable M=MutableCollection Q=Equatable T=Sequence U=UnsignedInteger X=RangeExpression Y=RawRepresentable \
        Z=SignedInteger e=Decodable j=Numeric k=RandomAccessCollection l=Collection m=RangeReplaceableCollection \
        t=IteratorProtocol x=Strideable y=StringProtocol z=BinaryInteger
        """).merging(table("""
        A=Actor F=Executor I=AsyncIteratorProtocol f=SerialExecutor h=TaskExecutor i=AsyncSequence
        """, prefix: "c")) { first, _ in first }

    static let builtins = table("""
        A=ImplicitActor b=BridgeObject B=UnsafeValueBuffer c=RawUnsafeContinuation D=DefaultActorStorage \
        d=NonDefaultDistributedActorStorage e=Executor I=IntLiteral j=Job o=NativeObject O=UnknownObject \
        p=RawPointer P=PackIndex t=SILToken w=Word
        """)
}

/// RFC 3492 with the digits and delimiter of the Swift mangling.
enum SMPunycode {
    static func decode(_ input: [UInt8], _ work: inout SMWork) throws -> String {
        let bad = SMDeclined("malformedMangling")
        var output: [Int] = []
        var position = 0
        if let delimiter = input.lastIndex(of: UInt8(ascii: "_")) {
            output = input[..<delimiter].map(Int.init)
            position = delimiter + 1
        }
        var code = 128, index = 0, bias = 72
        let limit = 1 << 40
        while position < input.count {
            let old = index
            var weight = 1, k = 36
            while true {
                guard position < input.count else { throw bad }
                let byte = input[position]
                position += 1
                let digit: Int
                if byte >= 97 && byte <= 122 { digit = Int(byte) - 97 }
                else if byte >= 65 && byte <= 74 { digit = Int(byte) - 65 + 26 }
                else { throw bad }
                guard digit <= (limit - index) / weight else { throw bad }
                index += digit * weight
                let threshold = k <= bias ? 1 : k >= bias + 26 ? 26 : k - bias
                if digit < threshold { break }
                guard weight <= limit / (36 - threshold) else { throw bad }
                weight *= 36 - threshold
                k += 36
            }
            let count = output.count + 1
            var delta = old == 0 ? (index - old) / 700 : (index - old) / 2
            delta += delta / count
            var step = 0
            while delta > 455 { delta /= 35; step += 36 }
            bias = step + (36 * delta) / (delta + 38)
            code += index / count
            index %= count
            guard code <= 0x10_ffff else { throw bad }
            try work.add(1 + (output.count - index) / 16)
            output.insert(code, at: index)
            index += 1
        }
        var scalars = String.UnicodeScalarView()
        for value in output {
            let real = value >= 0xd800 && value <= 0xd87f ? value - 0xd800 : value
            guard let scalar = UnicodeScalar(real) else { throw bad }
            scalars.append(scalar)
        }
        return String(scalars)
    }
}
