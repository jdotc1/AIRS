/// A plain sentence for every state, reason, openness reason, refusal and assumption of the slot calls
/// contract. Each lookup gives nil for a code it does not know; the page then shows the code itself.
/// The sentences of reasons have no closing period, so that they can stand inside another sentence.
enum SwiftCallWords {
    static func state(_ code: String) -> String? {
        switch code {
        case "proven": "Proven"
        case "function": "Call through a function value"
        case "convention": "Table kind proven, target not known"
        case "indicated": "Looks like a table call (no proof)"
        case "notSlot": "Not a table call"
        case "jumpTable": "Switch jump"
        case "unknown": "Unknown"
        default: nil
        }
    }

    static func table(_ code: String) -> String? {
        switch code {
        case "class": "class table"
        case "valueWitness": "value table"
        case "protocolWitness": "witness table"
        default: nil
        }
    }

    static func reason(_ code: String) -> String? {
        switch code {
        case "untracked": "the function's flow does not say what the register of the branch holds"
        case "noTable": "the address that is called was not taken from a table that is known"
        case "untypedTable": "a table is loaded, but nothing proves which kind of table it is"
        case "receiverNotProven":
            "the table comes from the object the function was called on, and that object's type is not proven"
        case "noSlot": "no method, operation or requirement of the table stands at this offset"
        case "recordDisagrees":
            "the table and the call disagree on whether an async record stands at this place"
        case "discriminatorDisagrees":
            "the signing value of the branch does not match the table's entry"
        case "tableExtent": "this is a switch whose table has no end that the image states"
        case "otherEntry":
            "the function can be entered in a way that its flow does not follow"
        case "pointersNotRead": "the pointers of the image were not read"
        case "importPointer": "the branch goes to an imported function"
        case "constantTarget": "the branch goes to one fixed address"
        case "accessorResume": "the call ends an access that an accessor in another image began"
        case "asyncReturn": "the branch returns from an async function"
        default: nil
        }
    }

    static func openReason(_ code: String) -> String? {
        switch code {
        case "baseUnknown": "the type of the object or value is not known"
        case "runtimeTable": "the runtime can make or change the table while the program runs"
        case "outsideImage": "the type or one of its functions is in another image"
        case "candidateUnknown": "not every function that can stand here is known"
        case "hierarchyUnknown": "not every class of the image was read, so a subclass can be missing"
        case "exportedClass": "a class of this family is exported, so another image can subclass it"
        case "notInternal": "the image does not show every way into the function that passes the value"
        case "callerUnknown": "a caller passes a value that is not known"
        case "resultUnknown": "the value is what another call returned, and that is not known"
        case "waysDiffer": "the paths that reach this call do not agree"
        default: nil
        }
    }

    /// `condition` is the number that stands with `notInternal`.
    static func condition(_ number: UInt64) -> String? {
        switch number {
        case 1: "a declaration, a pointer or a piece of code gives the function's address"
        case 2: "the function is exported or an entry point, or the image has no export list"
        case 3: "a relative word outside the code leads to it"
        case 4: "the pointers of the image were not all read"
        case 5: "no direct call from a fully followed function leads to it"
        default: nil
        }
    }

    static func refusal(_ code: String) -> String? {
        switch code {
        case "targetUnknown": "the register of the branch holds nothing that is known"
        case "contextNotSet": "the context register is not shown to be set for this call"
        case "noSibling": "no context value lies beside the called value"
        case "noRule": "no rule covers a call of this form"
        default: openReason(code)
        }
    }

    /// What an operation of a value table does, as the end of a sentence that begins with "It".
    static func operation(_ role: String) -> String? {
        switch role {
        case "destroy": "destroys a value"
        case "initializeWithCopy": "copies a value into new memory"
        case "assignWithCopy": "copies a value over another one"
        case "initializeWithTake": "moves a value into new memory"
        case "assignWithTake": "moves a value over another one"
        case "initializeBufferWithCopyOfBuffer": "copies a value from one buffer to another"
        case "getEnumTagSinglePayload": "reads the case of an enum around the value"
        case "storeEnumTagSinglePayload": "sets the case of an enum around the value"
        case "getEnumTag": "reads the case of an enum value"
        case "destructiveProjectEnumData": "takes the payload out of an enum value"
        case "destructiveInjectEnumTag": "makes an enum value out of a payload"
        default: nil
        }
    }

    /// With which key and modifier the pointer that a branch takes is checked. A plain `blr` or `br` checks
    /// nothing itself: a word in front of it did.
    static func signed(form: String, key: String, constant: Int?, address: Bool?, reason: String?) -> String {
        let value = constant.map { "0x" + String($0, radix: 16) }
        let unsure = reason == "differs" ? "a constant that differs between paths" : "a constant that is not known"
        let modifier = switch (address, value) {
        case (true, "0x0"?): "an address"
        case (true, let value?): "an address and the constant \(value)"
        case (true, nil): "an address and \(unsure)"
        case (false, "0x0"?): "a zero modifier"
        case (false, let value?): "the constant \(value)"
        case (false, nil): unsure
        case (nil, _): "a modifier that is not known"
        }
        let checked = form == "blr" || form == "br" ? "The pointer was checked before the branch"
            : "The branch checks the signature"
        return "\(checked) with key \(key) and \(modifier)."
    }

    static func assumption(_ code: String) -> String? {
        switch code {
        case "calleeKeepsFrame": "a called function leaves this one's stack frame alone"
        case "brIsTailCall": "a jump through a register leaves this function for good"
        case "calleeKeepsSpills": "a called function does not change this one's stack frame or the value tables saved in it"
        case "storesKeepSpills":
            "a called function does not change this one's stack frame or the value tables saved in it, "
                + "and a store through an address that is not known does not overwrite such a table"
        case "contextKeepsTables":
            "nothing but the parts of this async function changes the value tables that they saved in its context"
        default: nil
        }
    }
}
