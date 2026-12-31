"""Hand-made cases of version 10 of the slot calls: the generic arguments that a method reads from the class metadata of
its receiver. The negative cases stand first: in each nothing proves that the word is a type.

cases.py loads this file and passes its own names to `build`, which adds cases for the images that are there."""
import struct


def build(G):
    At, site, case = G["At"], G["site"], G["case"]
    ldr, ldur, blr, RET = (G[n] for n in ("ldr", "ldur", "blr", "RET"))

    def indicated(loads):
        return {"state": "indicated", "table": "valueWitness", "basis": "metadataPassed", "offset": 8,
                "conventionReason": "typeNotProven", "loads": loads}

    # ------------------------------------------------------------------ the generic arguments of self

    # `grecv` is the method that the vtable of the generic class Gen names: 3 and 12 words in front of and behind the
    # address point, 2 immediate members. Its one type argument stands at 8 * (12 - 2) = 80.
    calls = G["IMAGES"][G["PLAIN"]]
    PARAMETER, FLAGS, METHOD = ("Gen", 60), ("Gen", 0), ("Gen.m0", 0)
    flags = struct.unpack_from("<I", calls.data, calls.offset(FLAGS))[0]

    def self_loads(offset):
        return [("isa", "load", 0), ("m", "load", offset), ("v", "load", -8), ("s", "slot", 8)]

    def argument(name, why, row=None, offset=80, edits=(), rows=None):
        case(name, "5.3 the arguments of self", why, {"grecv": [
            At("isa", ldr(8, 20)), At("m", ldr(1, 8, offset)), At("v", ldur(9, 1, -8)), At("s", ldr(10, 9, 8)),
            site(blr(10), "blr", row or indicated(self_loads(offset))), RET]}, edits, rows)

    argument("v10-self-integer-parameter", "the word is an integer", edits=[calls.write(PARAMETER, b"\x82")])
    argument("v10-self-pack-parameter", "a class with a pack has no readable arguments",
             edits=[calls.write(PARAMETER, b"\x81")])
    argument("v10-self-word-behind-the-arguments", "the word belongs to no key parameter", offset=88)
    argument("v10-self-word-in-front-of-the-arguments", "the word belongs to no key parameter", offset=72)
    # The method tables are then read wrongly from here on, so the next class of the image loses its receiver too.
    LOST_NEXT = {"state": "unknown", "reason": "receiverNotProven", "loads": [("isa", "load", 0), ("slot", "slot", 80)]}
    argument("v10-self-resilient-superclass", "the offsets are computed at run time",
             edits=[calls.u32(FLAGS, flags | 0x20000000)], rows={"mrecv": LOST_NEXT})
    argument("v10-self-negative-immediate-members", "the offsets are not those of the sizes",
             edits=[calls.u32(FLAGS, flags | 0x10000000)])
    argument("v10-self-own-argument", "the method releases a value of the class's own argument", {
        "state": "convention", "table": "valueWitness", "offset": 8, "loads": self_loads(80),
        "convention": {"role": "destroy", "origin": "selfArgument", "register": 1, "kept": [],
                       "metadataFrom": {"root": "argument", "register": 20, "loads": [0, 80]}}})
