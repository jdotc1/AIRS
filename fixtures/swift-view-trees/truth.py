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

    def declared(self, usr: str) -> str:
        """The name of the type whose initializer a USR names."""
        if usr not in self.types:
            text = subprocess.run(["xcrun", "swift-demangle", "--simplified", "$s" + usr[2:]],
                                  capture_output=True, text=True, check=True).stdout.strip()
            found = re.search(r"([A-Za-z_]\w*)(?:<[^.]*>)?\.init", text)
            self.types[usr] = found.group(1) if found else text
        return self.types[usr]

    def address(self, owner: str, path: tuple, before: str = "") -> str | None:
        """The address of `owner.body` or of a closure in it; None when the twin has no such function."""
        text = f"{owner}.body.getter"
        for discriminator in path:
            text = f"closure #{discriminator + 1} in {text}"
        return self.symbols.get(before + text)

    def witness(self, owner: str) -> str | None:
        """The address of the function in the witness table of `owner` that gives its body."""
        pattern = rf"protocol witness for (View|App)\.body\.getter in conformance {owner}(<.*>)?"
        return next((a for n, a in self.symbols.items() if re.fullmatch(pattern, n)), None)

    def closure(self, expression, owner: str, path: tuple) -> dict:
        """One closure or function reference given as an argument."""
        if expression["_kind"] == "capture_list":
            expression = expression["closure_body"]
        if expression["_kind"] == "closure_expr":
            here = path + (int(expression["discriminator"]),)
            captures = [one["decl"]["base_name"] for one in expression.get("captures", [])]
            return {"form": "closure", "address": self.address(owner, here),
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

    def component(self, expression: dict, owner: str, path: tuple) -> list:
        name, arguments = self.built(expression)
        if name is None:
            return [self.view(expression, owner, path)]
        if name == "buildExpression":
            return [self.view(arguments[0]["expr"], owner, path)]
        return []  # it only joins components that are listed already

    def block(self, brace: dict, owner: str, path: tuple) -> list:
        """The components of one block of a result builder, in the order of the source."""
        found = []
        for element in brace.get("elements", []):
            kind = element["_kind"]
            if kind == "pattern_binding_decl":
                for entry in element["pattern_entries"]:
                    if "original_init" in entry:
                        found += self.component(entry["original_init"], owner, path)
            elif kind == "if_stmt":
                other = element.get("else_stmt")
                if other and other["_kind"] == "if_stmt":
                    other = {"elements": [other]}
                found.append({"kind": "if", "then": self.block(element["then_stmt"], owner, path),
                              "else": self.block(other, owner, path) if other else []})
            elif kind == "switch_stmt":
                found.append({"kind": "switch", "cases": [self.block(case["body"], owner, path)
                                                          for case in element["cases"]]})
        if not found:  # a block that the builder leaves as one returned expression
            for element in brace.get("elements", []):
                if element["_kind"] == "return_stmt" and "result" in element:
                    found += self.component(element["result"], owner, path)
        return found

    def view(self, expression: dict, owner: str, path: tuple) -> dict:
        expression = unwrap(expression)
        node = {"kind": "view", "name": None, "literals": [], "labels": {}, "captures": [], "modifiers": []}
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
        for argument in arguments:
            label, value = argument.get("label", ""), unwrap(argument["expr"])
            while value["_kind"] == "function_conversion_expr":
                value = value["sub_expr"]
            function_value = value["_kind"] == "declref_expr" and label == "action"
            if value["_kind"] in ("closure_expr", "capture_list") or function_value:
                given = self.closure(value, owner, path)
                body, here = given.pop("body", None), given.pop("path", None)
                if target is node and label != "action":
                    node["closure"] = given["address"]
                    node["children"] = node.get("children", []) + self.block(body, owner, here)
                    if label == "label":
                        node.pop("closure")
                        node["labelClosure"] = given["address"]
                else:
                    target["action"] = given
                    node["captures"] += given.get("captures", [])
                continue
            found = literals(value)
            target["literals"] += found
            if found and label and target is node:
                node["labels"][label] = found[0]
        return node

    def body(self, struct: dict):
        """The brace of `var body`, or None."""
        for member in struct.get("members", []):
            if member["_kind"] == "var_decl" and name_of(member) == "body":
                for accessor in member.get("accessors", []):
                    if "body" in accessor:
                        return accessor["body"]
        return None

    def truth(self, image: str) -> dict:
        app, views = None, []
        for struct in self.tree["items"]:
            if struct["_kind"] != "struct_decl" or self.body(struct) is None:
                continue
            name, brace = name_of(struct), self.body(struct)
            record = {"type": f"{self.module}.{name}", "witness": self.witness(name),
                      "body": self.address(name, ())}
            is_app = any(one.get("protocol") == "s:7SwiftUI3AppP"
                         for one in struct.get("inherits", {}).get("conformances", []))
            if is_app:
                scenes = []
                for index, scene in enumerate(self.block(brace, name, ())):
                    title = [v for v in scene["literals"] if v != scene["labels"].get("id")]
                    scenes.append({"index": index, "kind": scene["name"], "title": title[0] if title else None,
                                   "id": scene["labels"].get("id"), "closure": scene.get("closure"),
                                   "modifiers": scene["modifiers"], "content": scene.get("children", [])})
                app = {**record, "scenes": scenes}
            else:
                views.append({**record, "content": self.block(brace, name, ())})
        return {"model": "swift-view-trees-v1", "image": image, "module": self.module, "app": app, "views": views}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--build", type=Path, required=True)
    folder = parser.parse_args().build.resolve()
    for record in json.loads((HERE / "manifest.json").read_text())["images"]:
        name = record["name"]
        program = Program(record["module"], json.loads((folder / f"{name}.ast.json").read_text()),
                          (folder / f"{name}.symbols").read_text())
        text = json.dumps(program.truth(name), indent=1) + "\n"
        (HERE / "truth" / f"{name}.json").write_text(text)
        print(name)


if __name__ == "__main__":
    main()
