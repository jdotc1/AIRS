#!/usr/bin/env python3
"""Reference reader of `swift-parameter-calls-v1`: docs/swift/SWIFT_PARAMETER_CALLS_CONTRACT.md.

It rests on the slot call reader: one run of that reader gives the flow, the sites, the functions that are
internal, what functions return and the rows of the sites."""
import argparse
import importlib.util
import sys
from bisect import bisect_right
from pathlib import Path


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_HERE = Path(__file__).resolve().parent
P = _load('swift_slot_calls_reference', _HERE / 'swift_slot_calls_reference.py')
D, M, S = P.D, P.M, P.S
Refusal = P.Refusal
hexadecimal = P.hexadecimal

KIND = 'airs.swift-parameter-calls'
MODEL = 'swift-parameter-calls-v1'

REGISTERS = tuple(range(8))
MEMBER_LIMIT, TARGET_LIMIT, WALK_LIMIT = 64, 64, 256  # §5
ONE_TERM = ('load', 'plus', 'blend', 'isa', 'half', 'offset', 'code', 'amount')  # terms built on `term[1]`
AUTHENTICATES = ('blraa', 'blrab', 'braa', 'brab')  # and their zero-modifier forms
KINDS = ('function', 'import', 'null', 'parameter', 'unknown')
FROM = (None, 'null', 'new', 'loaded', 'ownContext', 'argument', 'unpaired', 'unknown')
NOT_FOLLOWED = ('loaded', 'context', 'stackArgument', 'result')
REASONS = ('addressTaken', 'exported', 'entriesNotListed', 'pointersNotRead', 'callerNotRead', 'noCaller',
           'unknownCaller', 'notFollowed', 'noSource')


def roots(term):
    """§6: the innermost terms."""
    if term[0] == 'either':
        return [root for arm in term[3:] for root in roots(arm)]
    if term[0] in ONE_TERM and isinstance(term[1], tuple):
        return roots(term[1])
    return [term]


def built(term, tags):
    """Whether the term is, or is built on, a term of `tags`."""
    if term[0] in tags:
        return True
    if term[0] == 'either':
        return any(built(arm, tags) for arm in term[3:])
    return term[0] in ONE_TERM and isinstance(term[1], tuple) and built(term[1], tags)


def known(state, register):
    """The term of a register, or None: nothing known."""
    term = state.get(register)
    if term is None or term == D.MAYBE or term[0] == 'amount' or P.is_joined(term):
        return None
    return term


def a_root(term, register):
    return any(root[0] == 'arg' and root[1] == register for root in roots(term))


class Parameters(P.Reader):
    """The slot call reader, which keeps its flow, and what is asked of parameters."""

    def settle(self, flow, sites):
        self.read_flow, self.read_sites = flow, sites
        super().settle(flow, sites)

    # ------------------------------------------------------------------ direct calls

    def prepare_calls(self, flow):
        self.flow_of = flow
        self.words_at = dict((address, word) for address, word in self.code_words())
        self.direct_memo, self.reading_memo, self.alone_memo = {}, {}, {}
        self.again = None

    def start_of(self, number):
        return self.flow_of.base + 4 * self.flow_of.starts[number]

    def holder_of(self, at):
        """The number of the function that holds the branch at `at`, or None."""
        flow = self.flow_of
        index = (at - flow.base) // 4
        number = bisect_right(flow.starts, index) - 1
        return number if number >= 0 and 0 <= index < len(flow.words) else None

    def calls_into(self, function):
        """§2: the direct calls of the function, ascending."""
        found = self.direct_memo.get(function)
        if found is None:
            found = self.direct_memo[function] = sorted(set(self.branches_to.get(function, ())))
        return found

    def branch_kind(self, at):
        kind = D.classify(self.words_at[at], at)[0]
        return 'bl' if kind == D.BL else 'b' if kind == D.B else 'conditional'

    # ------------------------------------------------------------------ §3 way by way

    def ways_reader(self):
        """A copy of this reader and of its flow, which reads ways; the work is the document's."""
        if self.again is None:
            other, again = P.copied(self), P.copied(self.flow_of)
            for name in ('context_memo', 'transparent_memo', 'users_memo', 'takes_memo', 'predecessors'):
                setattr(other, name, type(getattr(self, name))())
            again.reader = other
            inside = other.slots_inside(again) | other.led_inside(again, True)
            self.again = other, again, inside, {}
        return self.again

    def graph_of(self, number):
        other, again, _, graphs = self.ways_reader()
        found = graphs.get(number)
        if found is None:
            first, end = again.starts[number], again.ends[number]
            self.m.work(end - first)
            order, limits, cases = again.blocks(number)
            after = {block: set(again.successors(number, block, limits[block], cases)) for block in order}
            before: dict = {}
            for block, successors in after.items():
                for successor in successors:
                    before.setdefault(successor, set()).add(block)
            reached, pending = {first}, [first]
            while pending:
                for successor in after[pending.pop()] - reached:
                    reached.add(successor)
                    pending.append(successor)
            # Every meeting place is watched: a way can lead back to any of them.
            again.watch = frozenset(block for block, into in before.items() if len(into) > 1)
            again.entering = {}
            again.run(number)
            again.watch = frozenset()
            found = graphs[number] = order, limits, before, reached, again.entering
        return found

    def state_of_way(self, number, chain, way, index, limits, entering):
        """The registers in front of the branch at `index`, reached through `chain` from the way `way`."""
        again = self.ways_reader()[1]
        state = entering[way, chain[0]].copy()
        names = ('sites', 'reached', 'calls', 'exits', 'accessed', 'used', 'stacked', 'walked', 'framed', 'taken',
                 'crossed', 'spared')
        kept = {name: getattr(again, name) for name in names}
        for name, held in kept.items():
            setattr(again, name, type(held)())
        again.running, again.strict_now = number, number in again.strict
        again.home = again.base + 4 * again.starts[number]
        try:
            for block in chain:
                limit = limits[block]
                again.block_first, again.limit = block, limit
                self.m.work(limit - block + len(state.regs) + len(state.slots))
                again.walk(number, state, block, index if block == chain[-1] else limit, D.Facts())
        finally:
            for name, held in kept.items():
                setattr(again, name, held)
        return {r: t for r, t in state.regs.items() if t != D.MAYBE}

    def reading(self, at, wanted):
        """§3: the states that the direct call at `at` is read in, for the registers `wanted`: one, or one
        for each way."""
        key = at, wanted
        found = self.reading_memo.get(key)
        if found is not None:
            return found
        meet = self.flow_of.calls.get(at, {})
        found = [meet]
        if any(known(meet, register) is None for register in wanted):
            number = self.holder_of(at)
            other, again, inside, _ = self.ways_reader()
            if not self.unread and number not in inside:
                order, limits, before, reached, entering = self.graph_of(number)
                index = (at - self.flow_of.base) // 4
                site = [order[bisect_right(order, index) - 1]]
                place = other.place_of_ways(again, number, site, before, reached)
                if place:
                    found = self.all_ways(number, index, place, wanted, limits, before, reached, entering)
        self.reading_memo[key] = found
        return found

    def all_ways(self, number, index, place, wanted, limits, before, reached, entering):
        other, again = self.ways_reader()[:2]
        flow = self.flow_of

        def way(chain, block, then):
            state = self.state_of_way(number, chain, block, index, limits, entering)
            return {'order': (flow.base + 4 * (limits[block] - 1), then), 'chain': chain, 'block': block,
                    'state': state, 'stuck': False}

        ways = [way(place[0], block, ()) for block in place[1]]
        # The target first, until no way that lacks it can be replaced, then the context.
        for register in wanted:
            while True:
                lacking = sorted((w for w in ways if not w['stuck'] and known(w['state'], register) is None),
                                 key=lambda w: w['order'])
                replaced = False
                for one in lacking:
                    behind = other.place_of_ways(again, number, [one['block'], *one['chain']], before, reached)
                    if behind is None or len(ways) - 1 + len(behind[1]) > P.WAY_LIMIT:
                        one['stuck'] = True
                        continue
                    at, then = one['order']
                    ways.remove(one)
                    ways += [way(behind[0], block, (at, *then)) for block in behind[1]]
                    replaced = True
                if not replaced:
                    break
            # A way that is stuck for the target can still not be replaced for the context.
        return [w['state'] for w in sorted(ways, key=lambda w: w['order'])]

    # ------------------------------------------------------------------ §3 values

    def returned_set(self, term, number):
        """§5.4 of P, `Set(t)` of a `returned` in the function `number`: the functions, or None."""
        inputs = self.function_set(self.flow_of, term, self.start_of(number))
        self.solve([node for _, node in inputs if node])
        value = self.contribution(inputs, self.values, final=True)
        return sorted(value[1]) if value is not None and value[0] == 'functions' else None

    def solve(self, wanted):
        """The least solution of the nodes that P's document did not ask for, as P solves them."""
        inputs: dict = {}
        wanted = list(wanted)
        flow = self.flow_of
        while wanted:
            node = wanted.pop()
            if node in inputs or node in self.values:
                continue
            if node[0] == 'p':
                found = []
                for source, caller in self.internal[node[1]]:
                    self.m.work(1)
                    found += self.passed_term(flow, flow.calls[source].get(node[2]), self.start_of(caller))
            else:
                found = self.results(flow, node[1], node[2])
            inputs[node] = found
            wanted += [held for _, held in found if held]
        if not inputs:
            return
        values = self.values
        values.update(dict.fromkeys(inputs))
        dependents: dict = {}
        for node, found in inputs.items():
            for _, held in found:
                if held in inputs:
                    dependents.setdefault(held, []).append(node)

        def run(pending):
            while pending:
                node = pending.pop()
                self.m.work(1 + len(inputs[node]))
                value = P.join(values[node], self.contribution(inputs[node], values))
                if value != values[node]:
                    values[node] = value
                    pending += dependents.get(node, ())

        run(list(inputs))
        unanswered = {held for found in inputs.values() for strict, held in found
                      if held in inputs and strict is True and values[held] is None}
        for node in unanswered:
            values[node] = P.NOTHING
        run([held for node in unanswered for held in dependents.get(node, ())])

    def values_of(self, term, number):
        """§3: the values that a call in the function `number` passes for a term: [(kind, what)]."""
        if term is None:
            return [('unknown', 'notTracked')]
        if term[0] == 'either' and P.mark_of(term) is None:
            return [value for arm in term[3:] for value in self.values_of(arm, number)]
        if P.marked_within(term):
            return [('unknown', 'authenticated')]
        tag = term[0]
        if tag == 'a' and self.is_function(self.flow_of, term[1]):
            return [('function', term[1])]
        if tag == 'import' and self.fixed(term[1]):
            return [('import', term[1])]
        if tag == 'zero':
            return [('null', None)]
        if tag == 'arg' and term[1] in REGISTERS:
            return [('parameter', term[1])]
        if tag == 'returned':
            found = self.returned_set(term, number)
            if found is not None:
                return [('function', a) for a in found]
        if a_root(term, 20) or a_root(term, 22):
            reason = 'context'
        elif tag == 'stackArg':
            reason = 'stackArgument'
        elif built(term, ('load', 'word')):
            reason = 'loaded'
        elif tag == 'returned':
            reason = 'result'
        elif tag == 'a':
            reason = 'address'
        else:
            reason = 'other'
        return [('unknown', reason)]

    def context_of(self, term):
        """§4: (`from`, register or None) of one term that is no select."""
        if term is None:
            return 'unknown', None
        if term[0] == 'zero':
            return 'null', None
        found = self.context_from(self.flow_of, term) or 'unknown'
        return found, term[1] if found == 'argument' and term[0] == 'arg' else None

    def context_arms(self, term):
        if term is not None and term[0] == 'either':
            return [found for arm in term[3:] for found in self.context_arms(arm)]
        return [self.context_of(term)]

    def value_with_context(self, target, context, number):
        """§4, one value, one context: [((kind, what), (from, register))] of one state."""
        self.m.work(1)
        first = target is not None and target[0] == 'either' and P.mark_of(target) is None
        second = context is not None and context[0] == 'either'
        if first and second:
            if target[1:3] == context[1:3]:
                return [found for a, b in zip(target[3:], context[3:]) for found in self.value_with_context(a, b, number)]
            return [(value, ('unpaired', None)) for value in self.values_of(target, number)]
        if first:
            return [found for arm in target[3:] for found in self.value_with_context(arm, context, number)]
        values = self.values_of(target, number)
        return [(value, found) for value in values for found in self.context_arms(context)]

    def what_is_given(self, at, register, context=None):
        """What the direct call at `at` passes for `register`, each with its context (None without a context
        register, and of a call that is not read): a set of ((kind, what), context or None)."""
        key = at, register, context
        found = self.alone_memo.get(key)
        if found is not None:
            return found
        number = self.holder_of(at)
        if number is None:
            found = {(('unknown', 'noFunction'), None)}
        elif number in self.other:
            found = {(('unknown', 'otherEntry'), None)}
        else:
            found = set()
            wanted = (register,) if context is None else (register, context)
            for state in self.reading(at, wanted):
                self.m.work(1)
                if context is None:
                    found.update((value, None) for value in self.values_of(known(state, register), number))
                else:
                    found.update(self.value_with_context(known(state, register), known(state, context), number))
        self.alone_memo[key] = found
        return found

    def step_calls(self, function, register):
        """§4: what the direct calls of `function` have for `register` as a context: ([(from, at)], steps)."""
        items, steps = [], []
        for at in self.calls_into(function):
            self.m.work(1)
            number = self.holder_of(at)
            if number is None or number in self.other:
                items.append(('unknown', at))
                continue
            for state in self.reading(at, (register,)):
                for found, argument in self.context_arms(known(state, register)):
                    if argument is None:
                        items.append((found, at))
                    else:
                        steps.append((self.start_of(number), argument))
        return set(items), set(steps)

    # ------------------------------------------------------------------ the document

    def parameter_document(self) -> dict:
        slots = self.document()  # P's document: the rows of the sites
        flow, sites = self.read_flow, self.read_sites
        self.prepare_calls(flow)
        self.m.work(len(flow.words))
        rows = {row['address']: row for row in slots['calls']}

        # §6: every site is counted.
        through: dict = {}  # (function, q): [(address, observed, authenticated, pair)]
        not_covered, elsewhere = {}, {}

        def count(table, kind):
            table[kind] = table.get(kind, 0) + 1

        for index, number in sites:
            place = flow.base + 4 * index
            row = rows[hexadecimal(place)]
            form, register, _ = P.branch_form(flow.words[index])
            state = row['state']
            if state in ('proven', 'convention', 'indicated'):
                count(elsewhere, 'table')
                continue
            if state in ('notSlot', 'jumpTable'):
                count(elsewhere, 'notPointer')
                continue
            if number in self.other:
                count(not_covered, 'otherEntry')
                continue
            v = None if register == 31 else known(flow.sites.get(place, {}), register)
            if v is not None and v[0] == 'arg' and v[1] in REGISTERS:
                through.setdefault((self.start_of(number), v[1]), []).append((place, form, row, v))
                continue
            if v is not None and built(v, ('either',)) and any(r[0] in ('arg', 'stackArg') for r in roots(v)):
                count(not_covered, 'select')
            elif v is not None and v[0] == 'stackArg':
                count(not_covered, 'stackArgument')
            elif v is not None and a_root(v, 20):
                count(not_covered, 'captureBox')
            elif v is not None and a_root(v, 22):
                count(not_covered, 'asyncContext')
            elif v is not None and any(r[0] in ('arg', 'stackArg') for r in roots(v)):
                count(not_covered, 'field')
            elif v is None or any(r[0] == 'word' for r in roots(v)):
                count(not_covered, 'lost')
            else:
                count(elsewhere, 'notReceived')

        # §2: the parameters, reading each direct call for the target alone.
        parameters = set(through)
        handed: dict = {}  # (f, q): {(at, h, r)}
        pending = sorted(parameters)
        while pending:
            function, register = pending.pop()
            for at in self.calls_into(function):
                self.m.work(1)
                for (kind, what), _ in self.what_is_given(at, register):
                    if kind != 'parameter':
                        continue
                    new = self.start_of(self.holder_of(at)), what
                    handed.setdefault(new, set()).add((at, function, register))
                    if new not in parameters:
                        parameters.add(new)
                        pending.append(new)

        # §4: the context registers.
        registers: dict = {parameter: set() for parameter in parameters}
        pending = []

        def holds(parameter, register):
            held = registers.setdefault(parameter, set())
            if register not in held:
                held.add(register)
                pending.append((parameter, register))

        for (function, q), calls in through.items():
            for _, _, row, _ in calls:
                if row.get('context') == 'x20' and row.get('pair') == 'arguments' and q < 7:
                    holds((function, q), q + 1)
        while pending:
            (function, r), n = pending.pop()
            for at in self.calls_into(function):
                self.m.work(1)
                for (kind, what), context in self.what_is_given(at, r, n):
                    if kind == 'parameter' and context is not None and context[0] == 'argument' \
                            and context[1] is not None:
                        holds((self.start_of(self.holder_of(at)), what), context[1])

        # §3: the values of each direct call of each parameter.
        single = {p: next(iter(held)) if len(held) == 1 else None for p, held in registers.items()}
        values: dict = {}

        def values_for(parameter):
            found = values.get(parameter)
            if found is None:
                function, register = parameter
                found = values[parameter] = [(at, self.what_is_given(at, register, single.get(parameter)))
                                             for at in self.calls_into(function)]
            return found

        # §5: the walk.
        facts: dict = {}

        def fact(parameter):
            """(targets, symbols, null, unknown reasons, whether a value is no parameter, members named)."""
            found = facts.get(parameter)
            if found is None:
                functions, symbols, reasons, named = set(), set(), set(), set()
                null = other = False
                for at, passed in values_for(parameter):
                    self.m.work(1 + len(passed))
                    for (kind, what), _ in passed:
                        if kind == 'parameter':
                            named.add((self.start_of(self.holder_of(at)), what))
                            continue
                        other = True
                        if kind == 'function':
                            functions.add(what)
                        elif kind == 'import':
                            symbols.add(what)
                        elif kind == 'null':
                            null = True
                        else:
                            reasons.add(what)
                found = facts[parameter] = functions, symbols, null, reasons, other, named
            return found

        walks: dict = {}

        def walked(parameter):
            """(R or None when over 64, targets, symbols, null) of a parameter."""
            found = walks.get(parameter)
            if found is None:
                members, order = {parameter}, [parameter]
                for member in order:
                    for new in sorted(fact(member)[5]):
                        self.m.work(1)
                        if new not in members:
                            members.add(new)
                            order.append(new)
                    if len(order) > MEMBER_LIMIT:
                        break
                if len(order) > MEMBER_LIMIT:
                    found = None, set(), set(), False
                else:
                    functions, symbols, null = set(), set(), False
                    for member in order:
                        more = fact(member)
                        self.m.work(1 + len(more[0]) + len(more[1]))
                        functions |= more[0]
                        symbols |= more[1]
                        null = null or more[2]
                    if len(functions) + len(symbols) > TARGET_LIMIT:
                        found = None, set(), set(), False
                    else:
                        found = order, functions, symbols, null
                walks[parameter] = found
            return found

        # From which parameters an unknown value or a function that is not internal is reached.
        pending = list(parameters)
        seen = set(parameters)
        while pending:
            for new in fact(pending.pop())[5]:
                if new not in seen:
                    seen.add(new)
                    pending.append(new)
        named_by: dict = {}
        for parameter in seen:
            for new in fact(parameter)[5]:
                named_by.setdefault(new, []).append(parameter)
        bad = {p for p in seen if fact(p)[3] or p[0] not in self.internal}
        pending = list(bad)
        while pending:
            for source in named_by.get(pending.pop(), ()):
                self.m.work(1)
                if source not in bad:
                    bad.add(source)
                    pending.append(source)

        def condition_reason(function):
            condition = self.not_internal[function]
            if condition in (1, 3):
                return 'addressTaken'
            if condition == 2:
                entries = self.entry_points()[0]
                return 'exported' if self.exports and self.exports.get(function) or function in entries \
                    else 'entriesNotListed'
            if condition == 4:
                return 'pointersNotRead'
            return 'callerNotRead' if function in self.failing else 'noCaller'

        # §4: the pairs.
        step_memo, closed_memo, triple_memo = {}, {}, {}

        def step(one):
            found = step_memo.get(one)
            if found is None:
                found = step_memo[one] = self.step_calls(*one)
            return found

        def contexts_of(one):
            """(the steps that `one` reaches, their contexts), or None when over the limit."""
            if one in closed_memo:
                return closed_memo[one]
            order, reach = [one], {one}
            for member in order:
                for new in sorted(step(member)[1]):
                    self.m.work(1)
                    if new not in reach:
                        reach.add(new)
                        order.append(new)
                if len(order) > WALK_LIMIT:
                    closed_memo[one] = None
                    return None
            items, has = set(), set()
            into: dict = {}
            for member in order:
                more, steps = step(member)
                self.m.work(1 + len(more))
                items |= more
                if more or member[0] not in self.internal:
                    has.add(member)
                for new in steps:
                    into.setdefault(new, []).append(member)
            pending = list(has)
            while pending:
                for member in into.get(pending.pop(), ()):
                    if member not in has:
                        has.add(member)
                        pending.append(member)
            if len(has) != len(order) or any(member[0] not in self.internal for member in order):
                items = items | {('unknown', None)}
            found = closed_memo[one] = reach, items
            return found

        def triple(one):
            """(pairs that need no more, (value, step), triples, (parameter, context)) of the calls of a
            triple's function. A pair is (kind, what, from, at)."""
            found = triple_memo.get(one)
            if found is None:
                function, r, n = one
                pairs, expand, next_, sums = set(), set(), set(), set()
                for at in self.calls_into(function):
                    number = self.holder_of(at)
                    for (kind, what), context in self.what_is_given(at, r, n):
                        self.m.work(1)
                        if context is None:
                            continue
                        source, argument = context
                        if kind in ('function', 'import', 'null'):
                            if argument is None:
                                pairs.add((kind, what, source, at))
                            else:
                                expand.add(((kind, what), (self.start_of(number), argument)))
                        elif kind == 'parameter':
                            if argument is None:
                                sums.add(((self.start_of(number), what), source, at))
                            else:
                                next_.add((self.start_of(number), what, argument))
                found = triple_memo[one] = pairs, expand, next_, sums
            return found

        def pairs_of(begin):
            """The pairs of a parameter's walk, or None: over a limit."""
            order, seen_triples, steps, pairs = [begin], {begin}, set(), set()

            def over():
                return len(seen_triples) + len(steps) > WALK_LIMIT or len(pairs) > WALK_LIMIT

            for one in order:
                direct, expand, next_, sums = triple(one)
                self.m.work(1 + len(direct))
                pairs |= direct
                for new in sorted(next_):
                    if new not in seen_triples:
                        seen_triples.add(new)
                        order.append(new)
                for (kind, what), at_step in sorted(expand, key=repr):
                    found = contexts_of(at_step)
                    if found is None:
                        return None
                    steps |= found[0]
                    self.m.work(1 + len(found[1]))
                    pairs.update((kind, what, source, at) for source, at in found[1])
                    if over():
                        return None
                for member, source, at in sorted(sums, key=repr):
                    order_, functions, symbols, null = walked(member)
                    self.m.work(1 + len(functions) + len(symbols))
                    pairs.update(('function', a, source, at) for a in functions)
                    pairs.update(('import', s, source, at) for s in symbols)
                    if null:
                        pairs.add(('null', None, source, at))
                    if over():
                        return None
                if over():
                    return None
            return pairs

        # §8: the document.
        counts = {'sites': slots['counts']['sites'], 'outsideFunctions': slots['counts']['outsideFunctions'],
                  'calls': 0, 'callsComplete': 0, 'callsOpen': {}, 'notCovered': not_covered,
                  'elsewhere': elsewhere, 'functions': 0, 'internal': 0, 'parameters': 0, 'state': {},
                  'callers': 0, 'passes': {}}
        items = 0

        def add(n):
            nonlocal items
            items += n
            self.m.work(n)
            if items > M.ITEM_LIMIT:
                raise Refusal('documentLimit')

        functions = []
        by_function: dict = {}
        for function, q in sorted(parameters):
            by_function.setdefault(function, []).append(q)
        for function, its in by_function.items():
            internal = function in self.internal
            made = {'address': hexadecimal(function), 'internal': internal, 'parameters': []}
            if not internal:
                condition = made['condition'] = self.not_internal[function]
                at = self.way_in(flow, function) if condition == 1 else self.failing.get(function)
                if at is not None:
                    made['at'] = hexadecimal(at)
            counts['functions'] += 1
            counts['internal'] += internal
            add(1)
            for q in its:
                parameter = function, q
                members, targets, symbols, null = walked(parameter)
                limit = members is None
                reason = None
                if not internal:
                    state, reason = 'notInternal', condition_reason(function)
                elif limit:
                    state, reason = 'overLimit', 'limit'
                else:
                    found = set()
                    for member in members:
                        if member[0] not in self.internal:
                            found.add(condition_reason(member[0]))
                        found.update('notFollowed' if why in NOT_FOLLOWED else 'unknownCaller'
                                     for why in fact(member)[3])
                    if not any(fact(member)[4] for member in members):
                        found.add('noSource')
                    if found:
                        state, reason = 'unknownCaller', min(found, key=REASONS.index)
                    else:
                        state = 'closedButForImports' if symbols else 'closed'
                complete = reason is None
                open_ = {} if complete else {'openReason': reason}
                n = single.get(parameter)
                ambiguous = len(registers[parameter]) > 1
                summary = {'functions': [hexadecimal(a) for a in sorted(targets)], 'symbols': sorted(symbols)}
                if null:
                    summary['null'] = True
                written = {'register': q, 'state': state, 'complete': complete, **open_, 'summary': summary}
                if limit:
                    written['limit'] = True
                if n is not None:
                    written['contextRegister'] = n
                if ambiguous:
                    written['contextAmbiguous'] = True
                if not internal:
                    written['moreCallers'] = True
                if not limit:
                    unknown = []
                    for at, passed in values_for(parameter):
                        if any(kind == 'unknown' or kind == 'parameter'
                               and (self.start_of(self.holder_of(at)), what) in bad for (kind, what), _ in passed):
                            unknown.append(hexadecimal(at))
                    if unknown:
                        written['unknownAt'] = unknown
                    add(len(unknown))
                if n is not None and not limit:
                    pairs = pairs_of((function, q, n))
                    if pairs is None:
                        written['pairsOverLimit'] = True
                    else:
                        add(len(pairs))
                        written['pairs'] = [
                            {'kind': kind,
                             **({'address': hexadecimal(what)} if kind == 'function' else
                                {'symbol': what} if kind == 'import' else {}),
                             'from': source, **({} if at is None else {'at': hexadecimal(at)})}
                            for kind, what, source, at in sorted(
                                pairs, key=lambda x: (KINDS.index(x[0]), x[1] or 0, FROM.index(x[2]),
                                                      -1 if x[3] is None else x[3]))]
                count_of = len(targets) + len(symbols)
                calls = written['calls'] = []
                for place, form, row, v in sorted(through.get(parameter, ()), key=lambda c: c[0]):
                    call = {'address': hexadecimal(place), 'form': form, 'targetCount': count_of,
                            'complete': complete, **open_}
                    observed = {}
                    if row.get('context') == 'x20' and 'pair' in row:
                        observed['x20'] = 'pair'
                        if row['pair'] == 'arguments' and q < 7:
                            call['contextRegister'] = q + 1
                    elif row.get('contextBy') == 'targets':
                        observed['x20'] = 'targets'
                        if row.get('contextFrom'):
                            observed['from'] = row['contextFrom']
                    for key in ('errorCleared', 'errorTested'):
                        if row.get(key):
                            observed[key] = True
                    if form.startswith(AUTHENTICATES) or P.mark_of(v) is not None:
                        call['authenticated'] = True
                    if observed:
                        call['observed'] = {'basis': 'proven', **observed}
                    calls.append(call)
                    counts['calls'] += 1
                    if complete:
                        counts['callsComplete'] += 1
                    else:
                        counts['callsOpen'][reason] = counts['callsOpen'].get(reason, 0) + 1
                add(len(calls))
                written['handedOn'] = [{'at': hexadecimal(at), 'function': hexadecimal(to), 'register': r}
                                       for at, to, r in sorted(handed.get(parameter, ()))]
                add(len(written['handedOn']))
                callers = written['callers'] = []
                for at, passed in values_for(parameter):
                    number = self.holder_of(at)
                    entries = set()
                    for (kind, what), context in passed:
                        entries.add((kind, what, None if ambiguous or n is None else context))
                    passes = []
                    for kind, what, context in sorted(entries, key=lambda x: (
                            KINDS.index(x[0]), x[1] or 0, FROM.index(None if x[2] is None else x[2][0]),
                            -1 if x[2] is None or x[2][1] is None else x[2][1])):
                        value = {'kind': kind}
                        if kind == 'function':
                            value['address'] = hexadecimal(what)
                        elif kind == 'import':
                            value['symbol'] = what
                        elif kind == 'parameter':
                            value['register'] = what
                        elif kind == 'unknown':
                            value['reason'] = what
                        if context is not None:
                            source, argument = context
                            value['context'] = {'from': source} if argument is None \
                                else {'from': source, 'register': argument}
                        passes.append(value)
                        count(counts['passes'], kind)
                    callers.append({'at': hexadecimal(at),
                                    **({} if number is None else {'function': hexadecimal(self.start_of(number))}),
                                    'form': self.branch_kind(at), 'passes': passes})
                    add(1 + len(passes))
                counts['callers'] += len(callers)
                counts['parameters'] += 1
                count(counts['state'], state)
                add(1 + len(targets) + len(symbols))
                made['parameters'].append(written)
            functions.append(made)

        document = {'kind': KIND, 'schemaVersion': 1, 'model': MODEL, 'slotCallModel': slots['model'],
                    'flowModel': slots['flowModel'], 'slotModel': slots['slotModel'],
                    'metadataModel': slots['metadataModel'], 'functionModel': slots['functionModel'],
                    'image': slots['image'], 'counts': counts, 'functions': functions}
        S.limits(document)
        return document


def read_parameter_calls(data: bytes) -> dict:
    """The document of one thin image, or Refusal."""
    return Parameters(bytes(data)).parameter_document()


def canonical(document: dict) -> bytes:
    """M §12.1."""
    return M.canonical(document)


def lines(document: dict) -> bytes:
    """S §7: the document as JSON lines."""
    head = {key: value for key, value in document.items() if key != 'functions'}
    uuid = document['image'].get('uuid')
    named = {} if uuid is None else {'image': uuid}
    out = [canonical(dict(head, row='image'))]
    out += [canonical(dict(element, row='function', **named)) for element in document['functions']]
    return b''.join(out)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Read the Swift calls through parameters of a Mach-O image.')
    parser.add_argument('image')
    parser.add_argument('--arch', choices=('arm64', 'arm64e'))
    parser.add_argument('--lines', action='store_true', help='write JSON lines')
    options = parser.parse_args(argv)
    try:
        with open(options.image, 'rb') as handle:
            data = handle.read(4 * M.IMAGE_LIMIT + 1)
        document = read_parameter_calls(M.select_slice(data, options.arch))
        output = lines(document) if options.lines else canonical(document)
    except Refusal as refusal:
        print(refusal.code, file=sys.stderr)
        return 2
    except OSError as error:
        print(error.strerror or 'unreadable', file=sys.stderr)
        return 1
    sys.stdout.buffer.write(output)
    return 0


if __name__ == '__main__':
    sys.exit(main())
