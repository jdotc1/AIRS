#!/usr/bin/env python3
"""Write one truth file for each build of the view tree images. Maintainer script; needs Xcode.

Everything about the views comes from the compiler's typed syntax tree of the source
(`swiftc -dump-ast -dump-ast-format json`), and every address from the symbols of the unstripped
twin. No image byte is decoded, and nothing is loaded or run. `--build` names the folder of build.py.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
LITERALS = {"string_literal_expr", "integer_literal_expr", "float_literal_expr", "boolean_literal_expr"}


def name_of(node) -> str:
    return node.get("name", {}).get("base_name", {}).get("name", "")


def nodes(value):
    """Every syntax node under a value, in order."""
    if isinstance(value, dict):
        if "_kind" in value:
            yield value
        for one in value.values():
            yield from nodes(one)
    elif isinstance(value, list):
        for one in value:
            yield from nodes(one)


def unwrap(expression):
    """The expression behind conversions, injections into optionals and the like."""
    while expression.get("_kind") != "call_expr" and isinstance(expression.get("sub_expr"), dict):
        expression = expression["sub_expr"]
    return expression


def literals(expression) -> list:
    """The literals of one argument, as the source writes them; closures and key paths are not searched."""
    kind = expression.get("_kind")
    if kind in LITERALS:
        return [str(expression["value"])]
    if kind in ("closure_expr", "capture_list", "keypath_expr", "type_expr", "default_argument_expr"):
        return []
    found = []
    for key, value in expression.items():
        if key in ("decl", "type", "objc_string_literal"):
            continue
        for one in value if isinstance(value, list) else [value]:
            if isinstance(one, dict):
                found += literals(one)
    return found


def given_by(expression: dict) -> dict:
    """What the source gives a captured name: a literal, a property of `self`, or nothing that is known."""
    kind = expression.get("_kind")
    if kind in LITERALS:
        return {"literal": expression["value"]}
    if kind == "member_ref_expr" and unwrap(expression.get("base", {})).get("decl", {}).get("base_name") == "self":
        return {"field": expression.get("decl", {}).get("base_name")}
    inner = expression.get("sub_expr")
    if isinstance(inner, dict):
        return given_by(inner)
    arguments = expression.get("args", {}).get("args", []) if kind == "call_expr" else []
    return given_by(arguments[0]["expr"]) if len(arguments) == 1 and "builtin" in json.dumps(expression)[:400].lower() else {}


def returns(statement: dict) -> bool:
    """Whether a branch of an `if` or a `switch` itself returns; a `return` of a closure in it does not count."""
    branches = [statement.get("then_stmt"), statement.get("else_stmt"),
                *(case.get("body") for case in statement.get("cases", []))]
    return any(one["_kind"] == "return_stmt" or one["_kind"] in ("if_stmt", "switch_stmt") and returns(one)
               for branch in branches if branch
               for one in ([branch] if branch["_kind"] == "if_stmt" else branch.get("elements", [])))


def chooses_values(statement: dict) -> bool:
    """Whether an `if` or a `switch` chooses values, not what stands on the screen: no result builder
    made it, and no branch of it returns."""
    return statement["_kind"] in ("if_stmt", "switch_stmt") \
        and not re.search(r'\$__builder|"build[A-Z][A-Za-z]*"', json.dumps(statement)) and not returns(statement)


SLOTTED = ("Slots", "Stored", "Orchard")  # the programs whose truth also states places among neighbours and stored actions


def called(expression: dict) -> str | None:
    """The name of the function or type that a call calls."""
    return next((one["decl"]["base_name"] for one in nodes(expression.get("fn", {})) if "decl" in one
                 and isinstance(one["decl"].get("base_name"), str)), None)


def local(expression: dict) -> str | None:
    """The name that an expression reads, when it only reads one declaration."""
    one = unwrap(expression)
    return one.get("decl", {}).get("base_name") if one.get("_kind") == "declref_expr" else None


class Program:
    def __init__(self, module: str, tree: dict, symbols: str):
        self.module, self.tree = module, tree
        self.symbols: dict = {}
        rows = [line.split() for line in symbols.splitlines()]
        rows = [(row[0], row[2]) for row in rows if len(row) == 3 and row[1] in "tT"]
        names = subprocess.run(["xcrun", "swift-demangle", "--simplified"], input="\n".join(s for _, s in rows),
                               capture_output=True, text=True, check=True).stdout.splitlines()
        for (address, _), name in zip(rows, names):
            self.symbols.setdefault(name, hex(int(address, 16)))
        self.types: dict = {}  # USR: simplified name, filled as they are met
        self.shown_types: dict = {}
        self.parameters: list = []  # the generic parameters of the struct being walked
        self.locals: dict = {}
        self.generic: dict = {}  # view name: its generic parameters, as the source declares them
        self.slotted = module in SLOTTED
        self.owner_type, self.properties = "", {}  # of the struct being walked: name: is its type optional
        self.either: dict = {}  # a local that holds one of two values: the two expressions
        self.assigned: dict = {}  # a local that branches give a closure: those closures

    def declared(self, usr: str) -> str:
        """The name of the type whose initializer a USR names."""
        if usr not in self.types:
            text = subprocess.run(["xcrun", "swift-demangle", "--simplified", "$s" + usr[2:]],
                                  capture_output=True, text=True, check=True).stdout.strip()
            found = re.search(r"([A-Za-z_]\w*)(?:<[^.]*>)?\.init", text)
            self.types[usr] = found.group(1) if found else text
        return self.types[usr]

    def shown(self, mangled: str) -> str:
        """The simplified name of a type from the tree."""
        if mangled not in self.shown_types:
            self.shown_types[mangled] = subprocess.run(["xcrun", "swift-demangle", "--simplified", "--compact", mangled],
                                                       capture_output=True, text=True, check=True).stdout.strip()
        return self.shown_types[mangled]

    def short(self, text: str) -> str:
        """A type's name without its generic arguments; `A`, `B`: the generic parameters of the view walked."""
        text = text.split("<")[0]
        if len(text) == 1 and ord(text) - ord("A") in range(len(self.parameters)):
            return self.parameters[ord(text) - ord("A")]
        return text.rsplit(".", 1)[-1]

    def generics(self, text: str) -> list:
        """The short names of a type's generic arguments."""
        found, depth, start = [], 0, 0
        for index, one in enumerate(text):
            if one in "<(":
                depth += 1
                start = index + 1 if depth == 1 else start
            elif one in ">)" or one == "," and depth == 1:
                if depth == 1:
                    found.append(self.short(text[start:index].strip()))
                    start = index + 1
                depth -= one != ","
        return found

    def address(self, owner: str, path: tuple, before: str = "") -> str | None:
        """The address of `owner.body` or of a closure in it; None when the twin has no such function."""
        # `owner` is a type, for its body, or the whole name of another root function.
        text = owner if " " in owner or "(" in owner else f"{owner}.body.getter"
        for discriminator in path:
            text = f"closure #{discriminator + 1} in {text}"
        # An optimized closure can carry the optimizer's word for the form it gave it.
        return self.symbols.get(before + text) or self.symbols.get(before + "specialized " + text)

    def witness(self, owner: str) -> str | None:
        """The address of the function in the witness table of `owner` that gives its body."""
        within = owner.replace(".", r"(<[^.]*>)?\.")
        pattern = rf"protocol witness for (View|App)\.body\.getter in conformance {within}(<[^.]*>)?"
        return next((a for n, a in self.symbols.items() if re.fullmatch(pattern, n)), None)

    def closure(self, expression, owner: str, path: tuple) -> dict:
        """One closure or function reference given as an argument."""
        bound: dict = {}  # what a capture list binds: name: what it was given
        if expression["_kind"] == "capture_list":
            for binding in expression.get("captures", []):
                for entry in binding.get("pattern_entries", []):
                    name = next(n["base_name"]["name"] for n in nodes(entry["pattern"]) if n["_kind"] == "decl_name")
                    bound[name] = given_by(entry.get("processed_init", entry.get("original_init", {})))
            expression = expression["closure_body"]
        if expression["_kind"] == "closure_expr":
            here = path + (int(expression["discriminator"]),)
            captures = [one["decl"]["base_name"] for one in expression.get("captures", [])]
            typed = [{"name": one["decl"]["base_name"], "type": self.shown(one["decl"]["type_usr"]),
                      **bound.get(one["decl"]["base_name"], self.locals.get(one["decl"]["base_name"], {}))}
                     for one in expression.get("captures", []) if one["decl"].get("type_usr")]
            return {"captured": typed,"form": "closure", "address": self.address(owner, here),
                    "forwarder": self.address(owner, here, "partial apply for "), "captures": captures,
                    "path": here, "body": expression["body"]}
        function = expression["decl"]["base_name"]
        return {"form": "function", "function": function,
                "address": next((a for n, a in self.symbols.items() if re.fullmatch(function + r"\(.*\)", n)), None)}

    @staticmethod
    def built(expression: dict):
        """For a call that the builder added, its method's name and arguments; otherwise (None, [])."""
        expression = unwrap(expression)
        if expression.get("_kind") == "call_expr":
            function = unwrap(expression["fn"])
            if function["_kind"] == "dot_syntax_call_expr":
                name = function["fn"]["decl"]["base_name"]
                if name.startswith("build"):
                    return name, expression["args"]["args"]
        return None, []

    def read(self, expression: dict, path: tuple) -> tuple:
        """The expression that a `let` of the body was given, when this one only reads it, and where its
        closures are: in the body itself."""
        inner = unwrap(expression)
        if inner.get("_kind") == "declref_expr" and inner.get("decl", {}).get("base_name") in self.bound:
            return self.bound[inner["decl"]["base_name"]], ()
        return expression, path

    def component(self, expression: dict, owner: str, path: tuple) -> list:
        name, arguments = self.built(expression)
        read = local(arguments[0]["expr"] if name == "buildExpression" else expression)
        if read in self.either:
            return [{"kind": "either", "local": True,
                     "of": [self.view(one, owner, ()) for one in self.either[read]]}]
        if self.slotted and read in self.bound:  # made where the `let` or `var` stands, only read here
            return [{**self.view(self.bound[read], owner, ()), "local": True}]
        if name is None:
            expression, path = self.read(expression, path)
            return [self.view(expression, owner, path)]
        if name == "buildExpression":
            expression, path = self.read(arguments[0]["expr"], path)
            return [self.view(expression, owner, path)]
        return []  # it only joins components that are listed already

    def block(self, brace: dict, owner: str, path: tuple) -> list:
        """The components of one block of a result builder, in the order of the source."""
        found = []
        for element in brace.get("elements", []):
            kind = element["_kind"]
            if chooses_values(element):
                continue
            if kind == "pattern_binding_decl":
                for entry in element["pattern_entries"]:
                    named = json.dumps(entry.get("pattern", {}))
                    if "original_init" in entry and "$__builder" in named:
                        found += self.component(entry.get("processed_init", entry["original_init"]), owner, path)
            elif kind == "if_stmt":
                other = element.get("else_stmt")
                if other and other["_kind"] == "if_stmt":
                    other = {"elements": [other]}
                then = self.block(element["then_stmt"], owner, path)
                if '"buildLimitedAvailability"' in json.dumps(element["then_stmt"]):
                    for node in then:  # the branch's static type, as the builder erases it
                        node["type"] = "AnyView"
                found.append({"kind": "if", "then": then,
                              "else": self.block(other, owner, path) if other else []})
            elif kind == "switch_stmt":
                found.append({"kind": "switch", "cases": [self.block(case["body"], owner, path)
                                                          for case in element["cases"]]})
        if not found:  # a block that the builder leaves as one returned expression
            for element in brace.get("elements", []):
                if element["_kind"] == "return_stmt" and "result" in element:
                    found += self.component(element["result"], owner, path)
        return found

    def stored(self, expression: dict):
        """(holder, name, initial expression) when an expression reads a static property of a declared type."""
        for one in nodes(expression):
            if one["_kind"] != "member_ref_expr":
                continue
            member = one.get("decl", {}).get("base_name")
            for holder in self.tree["items"]:
                for binding in holder.get("members", []):
                    if binding["_kind"] != "pattern_binding_decl":
                        continue
                    for entry in binding["pattern_entries"]:
                        if member and any(n.get("_kind") == "decl_name" and n["base_name"].get("name") == member
                                          for n in nodes(entry.get("pattern", {}))) and "original_init" in entry:
                            return name_of(holder), member, entry["original_init"]
        return None

    def returned(self, brace: dict):
        """The expression that a body without a result builder returns."""
        for element in brace.get("elements", []):
            if element["_kind"] == "return_stmt" and "result" in element:
                result = element["result"]
                while isinstance(result.get("sub_expr"), dict):
                    result = result["sub_expr"]
                return result
        return None

    def scenes(self, struct: dict) -> list:
        """The scenes of an App, through one helper method and static properties that hold a scene."""
        brace, owner, given = self.body(struct), name_of(struct), {}
        result = self.returned(brace)
        if result is not None and result.get("_kind") == "call_expr":
            function = unwrap(result["fn"])
            if function["_kind"] == "dot_syntax_call_expr" \
                    and unwrap(function["args"]["args"][0]["expr"]).get("decl", {}).get("base_name") == "self":
                helper = function["fn"]["decl"]["base_name"]
                method = next(m for m in struct["members"] if m["_kind"] == "func_decl" and name_of(m) == helper)
                # A local `let` of the body that is handed to the helper stands for the property it reads.
                local = {}
                for element in brace["elements"]:
                    if element["_kind"] == "pattern_binding_decl":
                        for entry in element["pattern_entries"]:
                            found = self.stored(entry.get("processed_init", entry.get("original_init", {})))
                            named = [n for n in nodes(entry["pattern"]) if n["_kind"] == "decl_name"]
                            if found and named:
                                local[named[0]["base_name"]["name"]] = found
                parameters = [name_of(n) for n in method["params"]["params"]]
                for parameter, argument in zip(parameters, result["args"]["args"]):
                    read = unwrap(argument["expr"]).get("decl", {}).get("base_name")
                    if read in local:
                        given[parameter] = local[read]
                brace, owner = method["body"], f"{owner}.{helper}<A>(_:)"
        found = []
        for scene in self.block(brace, owner, ()):
            if scene["name"] in given:
                holder, member, initial = given[scene["name"]]
                root = f"variable initialization expression of static {holder}.{member}"
                scene = self.view(initial, root, ())
                scene["holder"] = f"{holder}.{member}"
            found.append(scene)
        return found

    def passes(self, expression: dict) -> list:
        """[type, label, text] for each string literal that an initializer in an argument is given; closures
        are not searched."""
        kind = expression.get("_kind")
        if kind in ("closure_expr", "capture_list", "keypath_expr", "default_argument_expr"):
            return []
        found = []
        if kind == "call_expr" and unwrap(expression["fn"])["_kind"] == "constructor_ref_call_expr":
            type_name = self.declared(unwrap(expression["fn"])["fn"]["decl"]["decl_usr"])
            for argument in expression["args"].get("args", []):
                value = unwrap(argument["expr"])
                if value["_kind"] in ("string_literal_expr", "ternary_expr", "if_expr"):
                    found += [[type_name, argument.get("label", ""), one] for one in literals(value)]
        for key, value in expression.items():
            if key not in ("decl", "type", "objc_string_literal", "processed_init"):
                for one in value if isinstance(value, list) else [value]:
                    if isinstance(one, dict):
                        found += self.passes(one)
        return found

    def returns_nothing(self, mangled: str) -> bool:
        return subprocess.run(["xcrun", "swift-demangle", "--compact", mangled], capture_output=True, text=True,
                              check=True).stdout.strip().endswith("-> ()")

    def held(self, value: dict) -> dict | None:
        """The stored property that an action is read from: its type, its name, and the properties of
        `self` that lead to a value of that type."""
        read = local(value)
        if read in self.properties:  # `if let name`
            return {"form": "stored", "type": self.owner_type, "field": read, "optional": self.properties[read]}
        if read in self.assigned:
            return {"form": "either", "addresses": [one["address"] for one in self.assigned[read]]}
        one, chain = unwrap(value), []
        while one.get("_kind") == "member_ref_expr":
            chain.append((one["decl"]["base_name"], one["base"]))
            one = unwrap(one["base"])
        if not chain or local(one) != "self":
            return None
        field, base = chain[0]
        holder = self.owner_type if len(chain) == 1 else self.shown(unwrap_type(base)).split("<")[0]
        holder = holder if holder.startswith(f"{self.module}.") else f"{self.module}.{holder}"
        return {"form": "stored", "type": holder, "field": field,
                "optional": len(chain) == 1 and self.properties.get(field, False),
                **({"through": [name for name, _ in reversed(chain[1:])]} if len(chain) > 1 else {})}

    def view(self, expression: dict, owner: str, path: tuple) -> dict:
        expression = unwrap(expression)
        node = {"kind": "view", "name": None, "literals": [], "labels": {}, "captures": [], "modifiers": []}
        if "type" in expression:
            whole = self.shown(expression["type"])
            node["type"] = self.short(whole)
        if expression["_kind"] != "call_expr":
            node["name"] = expression.get("decl", {}).get("base_name") or expression["_kind"]
            return node
        function = unwrap(expression["fn"])
        arguments = expression.get("args", {}).get("args", [])
        target = node
        receiver = unwrap(function["args"]["args"][0]["expr"]) if function["_kind"] == "dot_syntax_call_expr" else None
        if receiver is not None and receiver.get("decl", {}).get("base_name") == "self":  # a method of the view
            node["kind"], node["name"] = "call", function["fn"]["decl"]["base_name"]
        elif receiver is not None:  # a modifier, applied to the receiver
            node = self.view(receiver, owner, path)
            target = {"name": function["fn"]["decl"]["base_name"], "literals": []}
            node["modifiers"].append(target)
        elif function["_kind"] == "constructor_ref_call_expr":
            node["name"] = self.declared(function["fn"]["decl"]["decl_usr"])
        else:
            node["kind"] = "call"
            node["name"] = next((one["decl"]["base_name"] for one in nodes(function) if "decl" in one
                                 and one["decl"].get("base_name") != "self"), None)
        if target is node and node["name"] in self.generic and "type" in expression:
            node["generics"] = self.generics(whole)
        if target is not node and target["name"] == "modifier":
            target["types"] = [self.declared(n["decl"]["decl_usr"]) for a in arguments for n in nodes(a)
                               if n["_kind"] == "declref_expr" and n.get("decl", {}).get("base_name") == "init"]
        if function["_kind"] == "constructor_ref_call_expr":
            node["passes"] = node.get("passes", []) + self.passes(expression)
        else:  # a modifier or a method: what its arguments give, not what its receiver was given
            for argument in arguments:
                given = unwrap(argument["expr"])
                if given["_kind"] in ("string_literal_expr", "ternary_expr", "if_expr"):
                    node["passes"] = node.get("passes", []) + [[target["name"], argument.get("label", ""), one]
                                                               for one in literals(given)]
                else:
                    node["passes"] = node.get("passes", []) + self.passes(given)
        for argument in arguments:
            label, value = argument.get("label", ""), unwrap(argument["expr"])
            while value["_kind"] == "function_conversion_expr":
                value = value["sub_expr"]
            if self.slotted and label == "action" and (given := self.held(value)):
                target["action"] = given
                continue
            if self.slotted and node["name"] == "TupleView" and value["_kind"] == "tuple_expr":
                node["children"] = [self.view(*self.read(one, path)[:1], owner, self.read(one, path)[1])
                                    for one in value["elements"]]
                continue
            if self.slotted and label != "action" and value["_kind"] in ("closure_expr", "capture_list"):
                inner = value["closure_body"] if value["_kind"] == "capture_list" else value
                if self.returns_nothing(inner["type"]):  # a closure to keep, not content
                    given = self.closure(value, owner, path)
                    node.setdefault("given", {})[label] = given["address"]
                    continue
            function_value = value["_kind"] == "declref_expr" and label == "action"
            held = self.stored(value) if value["_kind"] == "member_ref_expr" and label != "action" else None
            if held and unwrap(held[2]).get("_kind") == "closure_expr":  # a closure that a property holds
                holder, member, initial = held
                root = f"variable initialization expression of static {holder}.{member}"
                given = self.closure(unwrap(initial), root, ())
                node["closure"] = given["address"]
                node["reference"] = f"{holder}.{member}"
                node["forwarder"] = next((a for n, a in self.symbols.items()
                                          if n.startswith("partial apply for thunk for")), None)
                node["children"] = self.block(given["body"], root, given["path"])
                continue
            if value["_kind"] in ("closure_expr", "capture_list") or function_value:
                given = self.closure(value, owner, path)
                body, here = given.pop("body", None), given.pop("path", None)
                if target is not node and label == "content":  # what a sheet or a toolbar holds
                    target["closure"] = given["address"]
                    target["children"] = self.block(body, owner, here)
                elif target is node and label != "action":
                    node["closure"] = given["address"]
                    # A scene's closure that captures is given to the scene as its forwarder.
                    if given.get("forwarder") and node["name"] in ("WindowGroup", "Window"):
                        node["forwarder"] = given["forwarder"]
                    node["children"] = node.get("children", []) + self.block(body, owner, here)
                    if label == "label":
                        node.pop("closure")
                        node["labelClosure"] = given["address"]
                else:
                    target["action"] = given
                    node["captures"] += given.get("captures", [])
                continue
            if self.slotted and node["kind"] == "call" and value["_kind"] == "call_expr" \
                    and unwrap(value["fn"])["_kind"] == "constructor_ref_call_expr":
                node.setdefault("handed", []).append(self.view(value, owner, path))
                continue
            found = literals(value)
            target["literals"] += found
            if found and label and target is node:
                node["labels"][label] = found[0]
        return node

    def statements(self, struct: dict, owner: str, brace: dict) -> dict:
        """Follow the locals of a body in the order of its statements, and give the calls that stand in
        no block of a builder: those thrown away and those made in a loop."""
        self.owner_type = f"{self.module}.{owner}"
        self.properties = {name_of(one): one.get("interface_type", "").endswith("SgD")
                           for one in struct.get("members", []) if one["_kind"] == "var_decl" and name_of(one) != "body"}
        self.either, self.assigned, found = {}, {}, {"discarded": [], "looped": []}

        def give(name: str, source: dict):
            if unwrap(source).get("_kind") == "call_expr":
                self.bound[name] = source
            elif local(source) in self.bound:
                self.bound[name] = self.bound[local(source)]

        for element in brace.get("elements", []):
            kind = element["_kind"]
            if kind == "pattern_binding_decl":
                for entry in element["pattern_entries"]:
                    named = [n for n in nodes(entry.get("pattern", {})) if n["_kind"] == "decl_name"]
                    initial = entry.get("processed_init", entry.get("original_init"))
                    if named and initial:
                        give(named[0]["base_name"]["name"], initial)
            elif kind == "assign_expr" and element["dest"]["_kind"] == "discard_assignment_expr":
                found["discarded"].append(element["src"])
            elif kind == "assign_expr" and local(element["dest"]):
                give(local(element["dest"]), element["src"])
            elif kind == "for_each_stmt":
                found["looped"] += [one for one in nodes(element) if one["_kind"] == "call_expr"
                                    and unwrap(one["fn"])["_kind"] == "constructor_ref_call_expr"
                                    and self.declared(unwrap(one["fn"])["fn"]["decl"]["decl_usr"]) == "Button"]
            elif kind == "if_stmt":
                for one in nodes(element):
                    if one["_kind"] == "call_expr" and called(one) == "swap":
                        names = [local(n) for a in one["args"]["args"] for n in nodes(a)
                                 if n["_kind"] == "declref_expr"]
                        values = [self.bound[n] for n in names]
                        self.either.update({names[0]: values, names[1]: values[::-1]})
                    elif one["_kind"] == "assign_expr" and local(one["dest"]):
                        source = unwrap(one["src"])
                        while source["_kind"] == "function_conversion_expr":
                            source = source["sub_expr"]
                        if source["_kind"] in ("closure_expr", "capture_list"):
                            self.assigned.setdefault(local(one["dest"]), []).append(self.closure(source, owner, ()))
        return found

    def groups(self, content: list, path: str, function: str | None, repeated: bool) -> list:
        """Each block of a builder, or tuple that the source writes, with its elements in order. A block
        of one element makes no tuple: that element is all that the block gives."""
        found, elements = [], []
        inner = []
        for index, node in enumerate(content):
            here = f"{path}/{index}"
            one = {"index": index, "kind": node["kind"]}
            one.update({key: node[key] for key in ("name", "type", "literals", "local", "given", "passes") if node.get(key)})
            if node.get("handed"):  # built here and given to a function of the program
                one["handed"] = [{key: each[key] for key in ("name", "literals") if key in each} | {
                    "action": each["action"].get("address")} for each in node["handed"]]
            if node.get("modifiers"):
                one["modifiers"] = [each["name"] for each in node["modifiers"]]
            if "action" in node:
                one["action"] = {key: value for key, value in node["action"].items()
                                 if key in ("form", "type", "field", "optional", "through", "address", "addresses",
                                            "forwarder", "function")}
            if node["kind"] == "either":
                one["of"] = [{key: each[key] for key in ("name", "literals", "action") if key in each}
                             for each in node["of"]]
                for each in one["of"]:
                    each.get("action", {}).pop("captured", None)
                    each.get("action", {}).pop("captures", None)
            elements.append(one)
            if node["kind"] == "if":
                inner += self.groups(node["then"], f"{here}/then", function, repeated)
                inner += self.groups(node["else"], f"{here}/else", function, repeated)
            if node.get("children"):
                inside = node.get("closure") or node.get("labelClosure")
                if node.get("name") == "TupleView":  # the source writes the tuple: it stands where its `let` does
                    inside = self.made
                inner += self.groups(node["children"], here, inside, repeated or node.get("name") == "ForEach")
        if elements:
            found.append({"group": path, "function": function, "count": len(elements),
                          **({"repeated": True} if repeated else {}), "elements": elements})
        return found + inner

    def body(self, struct: dict):
        """The brace of `var body`, or None."""
        for member in struct.get("members", []):
            if member["_kind"] == "var_decl" and name_of(member) == "body":
                for accessor in member.get("accessors", []):
                    if "body" in accessor:
                        return accessor["body"]
        return None

    def truth(self, image: str) -> dict:
        app, views, unplaced = None, [], []
        # Each struct with its name through the types around it, and the generic parameters of all of them.
        structs, waiting = [], [(one, "", {}, 0) for one in self.tree["items"]]
        defaults = {one["extended_type"].removeprefix("$s").removesuffix("_pD"): one
                    for one in self.tree["items"] if one["_kind"] == "extension_decl" and self.body(one)}
        while waiting:
            struct, around, letters, level = waiting.pop(0)
            if struct["_kind"] != "struct_decl":
                continue
            own = {parameter: chr(65 + i) + (str(level) if level else "")
                   for i, parameter in enumerate(self.generic.get(name_of(struct), []))}
            qualified, letters = around + name_of(struct), {**letters, **own}
            structs.append((struct, qualified, letters, level))
            waiting[:0] = [(one, qualified + ".", letters, level + bool(own)) for one in struct.get("members", [])]
        for struct, qualified, letters, level in structs:
            conforms = {one.get("protocol", "") for one in struct.get("inherits", {}).get("conformances", [])}
            self.parameters, self.bound = list(letters), {}
            for member in struct.get("members", []):  # helpers: the compiler may put them into any caller
                if member["_kind"] == "func_decl" and "body" in member and name_of(member) != "body":
                    unplaced += self.passes(member["body"])
            if self.body(struct) is None:
                # The default `body` of a protocol of this module.
                named = [p[2:-1] for p in conforms if p[2:-1] in defaults]  # the protocol's mangled name
                if named:
                    owner = re.sub(r"^\d+" + self.module + r"\d+", "", named[0])
                    views.append({"type": f"{self.module}.{qualified}", "witness": self.witness(qualified),
                                  "body": self.address(owner, ()),
                                  "content": self.block(self.body(defaults[named[0]]), owner, ())})
                    continue
                if any(one.endswith(("5ShapeP", "19NSViewRepresentableP")) for one in conforms):
                    views.append({"type": f"{self.module}.{qualified}", "witness": self.witness(qualified), "body": None,
                                  "content": []})
                continue
            self.locals = {}  # the `let`s of the body that are given a literal
            elements = self.body(struct).get("elements", [])
            lets = {name_of(one) for one in elements if one["_kind"] == "var_decl" and one.get("let")}
            for one in elements:
                if one["_kind"] == "pattern_binding_decl":
                    for entry in one["pattern_entries"]:
                        value = given_by(entry.get("original_init", {}))
                        let = [n for n in nodes(entry.get("pattern", {})) if n["_kind"] == "decl_name"]
                        if value and let and let[0]["base_name"]["name"] in lets:
                            self.locals[let[0]["base_name"]["name"]] = value
            for one in elements:
                if one["_kind"] == "pattern_binding_decl":
                    for entry in one["pattern_entries"]:
                        initial = entry.get("processed_init", entry.get("original_init"))
                        named = [n for n in nodes(entry.get("pattern", {})) if n["_kind"] == "decl_name"]
                        if initial and named and unwrap(initial).get("_kind") == "call_expr":
                            self.bound[named[0]["base_name"]["name"]] = initial
            name, brace = qualified, self.body(struct)
            if self.slotted:
                outside = self.statements(struct, qualified, brace)
            record = {"type": f"{self.module}.{name}", "witness": self.witness(name),
                      "body": self.address(name, ())}
            is_app = any(one.get("protocol") == "s:7SwiftUI3AppP"
                         for one in struct.get("inherits", {}).get("conformances", []))
            if is_app:
                scenes = []
                for index, scene in enumerate(self.scenes(struct)):
                    title = [v for v in scene["literals"] if v != scene["labels"].get("id")]
                    scenes.append({"index": index, "kind": scene["name"], "title": title[0] if title else None,
                                   "id": scene["labels"].get("id"), "closure": scene.get("closure"),
                                   "modifiers": scene["modifiers"], "content": scene.get("children", []),
                                   **{k: scene[k] for k in ("holder", "reference", "forwarder", "passes")
                                      if k in scene}})
                dropped = [self.view(one["src"], name, ()) for one in brace.get("elements", [])
                           if one["_kind"] == "assign_expr" and one["dest"]["_kind"] == "discard_assignment_expr"]
                app = {**record, "scenes": scenes,
                       "dropped": [{"kind": one["name"], "id": one["labels"].get("id"),
                                    "closure": one.get("closure"), "passes": one.get("passes", []),
                                    "content": one.get("children", [])} for one in dropped]}
            else:
                if level:
                    record["letters"] = letters
                elif self.parameters:
                    record["parameters"] = self.parameters
                # The strings that the statements of the body assign or keep, apart from what it returns.
                kept = [n["value"] for one in elements
                        if one["_kind"] in ("pattern_binding_decl", "assign_expr") and "$__builder" not in json.dumps(one)
                        or chooses_values(one)
                        for n in nodes(one) if n["_kind"] == "string_literal_expr"]
                if kept:
                    record["literals"] = kept
                views.append({**record, "content": self.block(brace, name, ())})
                if self.slotted:
                    views[-1].update({key: [self.view(one, name, ()) for one in found]
                                      for key, found in outside.items() if found})
                    self.made = record["body"]
                    views[-1]["groups"] = self.groups(views[-1]["content"], "body", record["body"], False)
        return {"model": "swift-view-trees-v2" if self.slotted else "swift-view-trees-v1", "image": image, "module": self.module, "app": app, "views": views,
                "unplaced": unplaced}


def unwrap_type(expression: dict) -> str:
    return unwrap(expression).get("type") or expression["type"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--modules", nargs="+", help="write only the truth of these modules")
    arguments = parser.parse_args()
    folder = arguments.build.resolve()
    for record in json.loads((HERE / "manifest.json").read_text())["images"]:
        if arguments.modules and record["module"] not in arguments.modules:
            continue
        name = record["name"]
        program = Program(record["module"], json.loads((folder / f"{name}.ast.json").read_text()),
                          (folder / f"{name}.symbols").read_text())
        source = (HERE / "sources" / f"{record['module']}.swift").read_text()
        program.generic = {view: re.findall(r"(\w+)\s*:", inside)
                           for view, inside in re.findall(r"struct (\w+)<([^<>]*)>\s*:", source)}
        text = json.dumps(program.truth(name), indent=1) + "\n"
        (HERE / "truth" / f"{name}.json").write_text(text)
        called = HERE / "truth" / "symbols"
        called.mkdir(exist_ok=True)
        functions = {address: symbol for symbol, address in program.symbols.items()}
        (called / f"{name}.json").write_text(json.dumps(functions, indent=0, sort_keys=True) + "\n")
        print(name)


if __name__ == "__main__":
    main()
