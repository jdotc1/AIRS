// Async functions of many shapes, for the lists of async parts.
// Compiled and inspected, never run.
public struct Fault: Error { public init() {} }

@inline(never) public func leaf(_ value: Int) async -> Int { value &* 3 }

public func nothing() async {}

@inline(never) public func chain(_ value: Int) async -> Int {
    let first = await leaf(value)
    let second = await leaf(first)
    let third = await leaf(second &+ first)
    return third
}

public func total(_ limit: Int) async -> Int {
    var sum = 0
    for index in 0..<limit {
        sum &+= await leaf(index)
        sum &+= await chain(index)
    }
    return sum
}

@inline(never) public func risky(_ value: Int) async throws -> Int {
    if await leaf(value) > 10 { throw Fault() }
    return value
}

public func guarded(_ value: Int) async -> Int {
    do {
        let first = try await risky(value)
        let second = try await risky(first)
        return second
    } catch {
        return await leaf(-1)
    }
}

public func split(_ value: Int) async -> Int {
    async let left = leaf(value)
    async let right = chain(value)
    return await left &+ right
}

public func fan(_ values: [Int]) async -> Int {
    await withTaskGroup(of: Int.self) { group in
        for value in values {
            group.addTask { await chain(value) }
        }
        var sum = 0
        for await part in group {
            sum &+= part
        }
        return sum
    }
}

public actor Tally {
    var count = 0
    public init() {}
    public func bump(_ amount: Int) -> Int {
        count &+= amount
        return count
    }
    public func settle(_ other: Tally) async -> Int {
        let theirs = await other.bump(1)
        count &+= await leaf(theirs)
        return count
    }
}

public func hop(_ first: Tally, _ second: Tally) async -> Int {
    let one = await first.bump(2)
    let two = await second.bump(one)
    return await first.settle(second) &+ two
}

@inline(never) public func apply(_ value: Int, _ body: (Int) async -> Int) async -> Int {
    await body(await body(value))
}

public func closures(_ base: Int) async -> Int {
    let first = await apply(base) { await leaf($0 &+ base) }
    let second = await apply(first) { value in await chain(value) }
    return second
}

public func resume(_ value: Int) async -> Int {
    let first = await withCheckedContinuation { (continuation: CheckedContinuation<Int, Never>) in
        continuation.resume(returning: value)
    }
    let second = await withUnsafeContinuation { (continuation: UnsafeContinuation<Int, Never>) in
        continuation.resume(returning: first)
    }
    return await leaf(second)
}

@MainActor public func onMain(_ value: Int) async -> Int {
    let first = await leaf(value)
    return await chain(first)
}

public func visit(_ value: Int) async -> Int {
    await onMain(await onMain(value))
}
