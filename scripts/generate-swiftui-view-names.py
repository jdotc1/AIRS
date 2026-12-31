#!/usr/bin/env python3
"""Generate the Swift table of SwiftUI views and modifiers from the interfaces of an SDK.

Only names are taken over, no code. Views are the public top-level structs that conform to a view
protocol; a modifier type is named after the functions whose inlinable bodies return it; and the
functions of the view protocols that return `some` say which of their type parameters are views.
"""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys


OUTPUT = 'native/Sources/AIRSCore/SwiftInterface/SwiftViewNames.swift'
MODULES = ('SwiftUICore', 'SwiftUI')
# A type parameter bound to one of these holds part of the structure.
CONTENT = frozenset(('View', 'Scene', 'Commands', 'ToolbarContent', 'TableRowContent', 'TableColumnContent',
                     'DynamicViewContent'))
ATTRIBUTE = r'(?:@[\w.]+(?:\((?:[^()]|\([^()]*\))*\))?|public|open|final|indirect|nonisolated|package|internal)\s+'
DECLARATION = re.compile(r'^\s*(?:' + ATTRIBUTE + r')*(struct|protocol|extension|class|enum|actor)\s+(.*)$')
FUNCTION = re.compile(r'(?:^|\s)func\s+(`?[^\s<(`]+`?)\s*')
PUBLIC = re.compile(r'(?:^|\s)(?:public|open)\s')
MODIFIER = re.compile(r'(?<![\w.])(?:self\.)?modifier\s*\(\s*(?=([A-Za-z_][\w.]*)\s*(<|\(|\{))')
WRAPPED = re.compile(r'ModifiedContent\s*\(\s*content:\s*self\s*,\s*modifier:\s*(?=([A-Za-z_][\w.]*)\s*(<|\(|\{))')
VALUE = re.compile(r'(?:^|\s)var\s+(\w+)\s*:\s*([A-Za-z_][\w.]*)\s*(?:\{|$)')
# The value that a modifier changes, when its type argument is not written.
KEY_PATH = re.compile(r'\(\s*keyPath:\s*\\\.(\w+)\b')


def clean(line):
    """A line without its string literals and comment, with one spelling for module names."""
    line = re.sub(r'"(?:\\.|[^"\\])*"', '""', line).split('//')[0]
    return line.replace('SwiftUICore::', 'SwiftUI.').replace('::', '.').replace('SwiftUICore.', 'SwiftUI.')


def split(text, separator=','):
    """The parts of `text` between separators that no bracket encloses."""
    parts, depth, start, index = [], 0, 0, 0
    while index < len(text):
        if text.startswith('->', index):
            index += 2
            continue
        character = text[index]
        if character in '([{<':
            depth += 1
        elif character in ')]}>':
            depth -= 1
        elif character == separator and depth == 0:
            parts.append(text[start:index])
            start = index + 1
        index += 1
    parts.append(text[start:])
    return [part.strip() for part in parts if part.strip()]


def bracketed(text, start):
    """The position after the bracket that closes the one at `start`."""
    depth, index = 0, start
    while index < len(text):
        if text.startswith('->', index):
            index += 2
            continue
        if text[index] in '([{<':
            depth += 1
        elif text[index] in ')]}>':
            depth -= 1
            if depth == 0:
                return index + 1
        index += 1
    raise ValueError(f'unbalanced declaration: {text[:120]}')


def bare(name):
    """A SwiftUI or Swift name without its module."""
    name = name.strip().removeprefix('~').strip()
    for module in ('SwiftUI.', 'Swift.'):
        name = name.removeprefix(module)
    return name


def protocols_of(text):
    return [bare(part) for part in split(text, '&')]


def constraints(clause):
    """`A : P, B == C` as pairs of the bounds of each name, and the names that are fixed to a type."""
    bounds, fixed = {}, set()
    for part in split(clause):
        if '==' in part:
            fixed.add(part.split('==')[0].strip())
        elif ':' in part:
            name, bound = part.split(':', 1)
            bounds.setdefault(name.strip(), []).extend(protocols_of(bound))
    return bounds, fixed


def header(text):
    """Name, type parameters, inherited names and where clause of a type or extension header."""
    text = text.split('{')[0].strip()
    text, _, clause = text.partition(' where ')
    match = re.match(r'[\w.`]+', text)
    name, rest = match.group(0), text[match.end():]
    parameters = []
    if rest.startswith('<'):
        end = bracketed(rest, 0)
        parameters, rest = split(rest[1:end - 1]), rest[end:]
    rest = rest.strip()
    inherited = [bare(item) for item in split(rest[1:])] if rest.startswith(':') else []
    return name, parameters, inherited, clause


class Tables:
    def __init__(self):
        self.structs = {}      # name -> type parameters
        self.conformances = {}  # name -> inherited names
        self.bounds = {}       # name -> parameter -> protocols
        self.refines = {}      # protocol -> protocols
        self.modifiers = {}    # modifier type -> function names
        self.concrete = {}     # (modifier type, argument) -> function names
        self.functions = []    # (protocol, name with labels, [bounds of each type parameter])
        self.environment = {}  # name of an environment value -> its type

    def bound(self, name, clause):
        for parameter, protocols in constraints(clause)[0].items():
            self.bounds.setdefault(name, {}).setdefault(parameter, set()).update(protocols)

    def view_protocols(self):
        found = set(CONTENT)
        grew = True
        while grew:
            grew = False
            for name, inherited in self.refines.items():
                if name not in found and found & set(inherited):
                    found.add(name)
                    grew = True
        return found

    def read(self, text):
        scopes, saved = [], []  # scopes: (kind, name) for each open brace
        body = None             # [depth, protocol, function, type parameters, lines]
        for raw in text.splitlines():
            stripped = raw.strip()
            if stripped.startswith('#'):
                # Both branches of a condition open the same scopes.
                if stripped.startswith('#if'):
                    saved.append(list(scopes))
                elif stripped.startswith(('#else', '#elseif')) and saved:
                    scopes[:] = saved[-1]
                    body = None
                elif stripped.startswith('#endif') and saved:
                    saved.pop()
                continue
            line = clean(raw)
            if scopes and scopes[-1] == ('extension', 'EnvironmentValues'):
                value = VALUE.search(line)
                if value:
                    self.environment[value.group(1)] = value.group(2).removeprefix('SwiftUI.')
            opened = self.declaration(line, scopes)
            if opened is None and body is None:
                opened = self.function(line, scopes)
                if opened is not None and opened[0] == 'func':
                    body = [len(scopes), *opened[1], []]
            if body is not None:
                body[4].append(line)
            for character in line:
                if character == '{':
                    scopes.append((opened[0], opened[1]) if opened is not None else ('block', None))
                    opened = None
                elif character == '}' and scopes:
                    scopes.pop()
                    if body is not None and len(scopes) <= body[0]:
                        self.returned(*body[1:])
                        body = None

    def declaration(self, line, scopes):
        match = DECLARATION.match(line)
        if match is None or '{' not in line:
            return None
        kind = match.group(1)
        name, parameters, inherited, clause = header(match.group(2))
        if kind == 'protocol':
            name = bare(name)
            self.refines.setdefault(name, set()).update(inherited)
            self.refines[name].update(constraints(clause)[0].get('Self', []))
        elif kind == 'extension':
            name = bare(name)
            if '.' not in name:
                self.conformances.setdefault(name, set()).update(inherited)
                self.bound(name, clause)
        elif kind == 'struct' and not scopes and PUBLIC.search(line[:match.start(1)]):
            names = []
            for parameter in parameters:
                parameter, _, bound = parameter.partition(':')
                parameter = parameter.strip().removeprefix('each ').removeprefix('let ').strip()
                names.append(parameter)
                if bound:
                    self.bounds.setdefault(name, {}).setdefault(parameter, set()).update(protocols_of(bound))
            self.structs[name] = names
            self.conformances.setdefault(name, set()).update(inherited)
            self.bound(name, clause)
        return kind, name

    def function(self, line, scopes):
        """A method of a protocol extension: notes its signature, and returns `func` when a body opens."""
        match = FUNCTION.search(line)
        if match is None or not scopes or scopes[-1][0] != 'extension' or not PUBLIC.search(line):
            return None
        protocol = scopes[-1][1]
        if protocol not in self.refines:
            return None
        name, rest = match.group(1).strip('`'), line[match.end():]
        generics = []
        if rest.startswith('<'):
            end = bracketed(rest, 0)
            generics, rest = split(rest[1:end - 1]), rest[end:]
        if not rest.startswith('('):
            return None
        end = bracketed(rest, 0)
        parameters, rest = split(rest[1:end - 1]), rest[end:].strip()
        # The default of a parameter may hold braces; the body starts after the result and its requirements.
        depth, opening, index = 0, -1, 0
        while index < len(rest):
            if rest.startswith('->', index):
                index += 2
                continue
            if rest[index] in '([<':
                depth += 1
            elif rest[index] in ')]>':
                depth -= 1
            elif rest[index] == '{' and depth == 0:
                opening = index
                break
            index += 1
        signature = rest if opening < 0 else rest[:opening]
        result, _, clause = signature.partition(' where ')
        bounds, fixed = constraints(clause)
        order, labels = [], []
        for generic in generics:
            generic, _, bound = generic.partition(':')
            generic = generic.strip().removeprefix('each ').removeprefix('let ').strip()
            if generic not in fixed:
                order.append(bounds.get(generic, []) + protocols_of(bound))
        for parameter in parameters:
            while parameter.startswith('@'):  # a builder can have type arguments and arguments
                end = re.match(r'@[\w.]+', parameter).end()
                while end < len(parameter) and parameter[end] in '<(':
                    end = bracketed(parameter, end)
                parameter = parameter[end:].lstrip()
            before, _, type_text = parameter.partition(':')
            words = before.split()
            labels.append(words[0].strip('`') if words else '_')
            for opaque in re.finditer(r'(?<![\w.])some\s+([\w.]+)', split(type_text, '=')[0] if type_text else ''):
                order.append([bare(opaque.group(1))])
        if re.search(r'(?<![\w.])some\s', result) and not name.startswith('_'):
            self.functions.append((protocol, name + '(' + ''.join(label + ':' for label in labels) + ')', order))
        if opening < 0:
            return None
        names = [generic.partition(':')[0].strip().removeprefix('each ').strip() for generic in generics]
        return 'func', (protocol, name, names)

    def returned(self, protocol, function, parameters, lines):
        """The modifier types that the body of a method of a view protocol returns."""
        if protocol not in self.view_protocols() or function == 'modifier':
            return
        text = ' '.join(lines)
        for pattern in (MODIFIER, WRAPPED):
            for match in pattern.finditer(text):
                name = bare(match.group(1))
                if not re.match(r'_|[A-Z]', name):
                    continue
                after = match.end() + len(match.group(1))
                after += len(text[after:]) - len(text[after:].lstrip())
                value = KEY_PATH.match(text, after)
                if value and not parameters and value.group(1) in self.environment:
                    # A function without a type parameter fixes it: `disabled` changes a `Swift.Bool`.
                    self.concrete.setdefault((name, self.environment[value.group(1)]), set()).add(function)
                    continue
                if text.startswith('<', after):
                    arguments = split(text[after + 1:bracketed(text, after) - 1])
                    first = bare(arguments[0])
                    if len(arguments) == 1 and first not in parameters and re.fullmatch(r'\w+', first):
                        # A written argument names the case: `_TraitWritingModifier<OnDeleteTraitKey>` is `onDelete`.
                        self.concrete.setdefault((name, first), set()).add(function)
                        continue
                self.modifiers.setdefault(name, set()).add(function)

    def content_protocols(self):
        """The view protocols whose values are part of the structure: not the shapes, which are drawn."""
        shapes, grew = {'Shape'}, True
        while grew:
            grew = False
            for name, inherited in self.refines.items():
                if name not in shapes and shapes & set(inherited):
                    shapes.add(name)
                    grew = True
        return self.view_protocols() - shapes

    def view_parameters(self, name):
        bounds, content = self.bounds.get(name, {}), self.content_protocols()
        return [(parameter, bool(bounds.get(parameter, set()) & content)) for parameter in self.structs.get(name, [])]

    def rows(self):
        views, content = self.view_protocols(), self.content_protocols()
        containers, leaves, modifiers, functions = [], [], [], []
        for name in sorted(self.structs):
            if not self.conformances.get(name, set()) & views:
                continue
            parameters = self.view_parameters(name)
            if any(view for _, view in parameters):
                containers.append(' '.join([name] + ['*' + p if view else p for p, view in parameters]))
            else:
                leaves.append(name)

        def named(names):
            return '|'.join(sorted([n for n in names if not n.startswith('_')] or names))

        for name, functions_of in self.modifiers.items():
            parameters = self.view_parameters(name)
            row = [name, named(functions_of)]
            if any(view for _, view in parameters):
                row += ['*' + p if view else p for p, view in parameters]
            modifiers.append(' '.join(row))
        # A function that takes any argument type can also have made the type of a fixed one.
        for (name, argument), functions_of in self.concrete.items():
            modifiers.append(f'{name}<{argument}> {named(functions_of | self.modifiers.get(name, set()))}')

        # `*` a view, `-` something that looks like one (a shape or a style), `.` neither, `?` overloads disagree.
        marks = {}
        for protocol, name, order in self.functions:
            if protocol not in views:
                continue
            mark = ''.join('*' if set(bounds) & content else
                           '-' if set(bounds) & (views | {'ShapeStyle'}) else '.' for bounds in order)
            if not mark:
                continue
            key = (f'{protocol}.{name}', len(mark))
            old = marks.get(key, mark)
            marks[key] = ''.join(a if a == b else '?' for a, b in zip(old, mark))
        for (key, _), mark in marks.items():
            functions.append(f'{key} {mark}')  # a row of dots says that none of them holds views
        return containers, leaves, sorted(modifiers), sorted(functions)


def render(version, containers, leaves, modifiers, functions):
    def table(name, comment, rows):
        lines = [f'    /// {comment}', f'    static let {name}: [String] = [']
        lines += [f'        "{row}",' for row in rows]
        return lines + ['    ]']

    lines = [f'// Generated by scripts/generate-swiftui-view-names.py from the SwiftUI interfaces of SDK {version}; do not edit.',
             '', '/// Names from the declarations of SwiftUI, one string for each row. A name without a module is in `SwiftUI`.',
             'enum SwiftViewNames {']
    lines += table('containers', 'A view with its type parameters; `*` marks those that hold views.', containers) + ['']
    lines += table('leaves', 'A view without such a parameter.', leaves) + ['']
    lines += table('modifiers', 'A modifier type, the functions that return it, and its type parameters when one holds a view.',
                   modifiers) + ['']
    lines += table('functions', 'For each type parameter of a function: `*` a view, `-` a shape or style, `.` neither, `?` unsure.',
                   functions)
    return '\n'.join(lines + ['}', ''])


def sdk_path(given):
    if given:
        return Path(given)
    return Path(subprocess.run(['xcrun', '--show-sdk-path'], check=True, capture_output=True, text=True).stdout.strip())


def generate(sdk):
    version = json.loads((sdk / 'SDKSettings.json').read_text(encoding='utf-8'))['Version']
    if re.fullmatch(r'[0-9]+(\.[0-9]+)*', version) is None:
        raise ValueError('the SDK version is not a version number')
    tables = Tables()
    texts = []
    for module in MODULES:
        path = sdk / f'System/Library/Frameworks/{module}.framework/Modules/{module}.swiftmodule'
        texts.append((path / 'arm64e-apple-macos.swiftinterface').read_text(encoding='utf-8'))
    # Protocols first: whether a body counts depends on which protocols refine View.
    for _ in range(2):
        tables.modifiers.clear()
        tables.concrete.clear()
        tables.functions.clear()
        for text in texts:
            tables.read(text)
    rows = tables.rows()
    for row in (row for group in rows for row in group):
        if re.search(r'["\\]', row):
            raise ValueError(f'row needs escaping: {row}')
    return render(version, *rows), [len(group) for group in rows]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--sdk', help='SDK to read; the default is the one `xcrun` shows')
    parser.add_argument('--check', action='store_true', help='compare instead of writing')
    arguments = parser.parse_args(argv)
    output = Path(__file__).resolve().parent.parent / OUTPUT
    content, counts = generate(sdk_path(arguments.sdk))
    print('containers %d, leaves %d, modifiers %d, functions %d' % tuple(counts))
    if arguments.check:
        if not output.is_file() or output.read_text(encoding='utf-8') != content:
            print(f'{OUTPUT} is out of date', file=sys.stderr)
            return 1
    else:
        output.write_text(content, encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
