"""§8.12 of the view tree contract: the slot flow of §8.10 with one state for each kind of path."""
from __future__ import annotations

import collections

import swift_view_trees_slots as S

STATE_LIMIT = 48    # states at one block
VISIT_TOTAL = 6_000  # blocks read, over all states


class State(S.State):
    """A state of §8.10, and what its paths did with the places of F."""

    def __init__(self):
        super().__init__()
        self.made = frozenset()   # places whose call ran
        self.gone = frozenset()   # places whose value was lost
        self.taken = frozenset()  # (place, point, M, element, path, moving word)

    def copy(self):
        other = super().copy()
        other.made, other.gone, other.taken = self.made, self.gone, self.taken
        return other

    def key(self):
        """What keeps two states apart. Sets only: no order of arrival is in it."""
        return (frozenset((at, value[0], value[1]) for at, value in self.live.items()),
                frozenset(self.tuples.items()), self.spent, self.written, self.unsafe, self.dirty,
                self.made, self.gone, self.taken)


class PathFlow(S.FunctionFlow):
    NOTES = S.FunctionFlow.NOTES + ('fallen', 'ends')

    def run(self):
        self.blocks()
        self.over, self.fallen = False, set()
        self.ends = collections.defaultdict(set)  # place: what the exits say of it
        states, work, visits = {}, collections.deque(), 0

        def arrive(leader, state):
            key = state.key()
            held = states.setdefault(leader, {})
            if key not in held:
                if len(held) >= STATE_LIMIT:
                    self.over = True
                    return
                held[key] = state.copy()
            elif not held[key].meet(state, self.lost):
                return
            work.append((leader, key))

        arrive(self.function, self.entry())
        while work and not self.over:
            leader, key = work.popleft()
            visits += 1
            if visits > VISIT_TOTAL:
                self.over = True
                break
            state = states[leader][key].copy()
            self.fallen = set()
            successors = self.block(leader, state)
            state.gone |= self.fallen
            for successor in successors:
                if successor in self.reached:
                    arrive(successor, state)

    def entry(self):
        entry = super().entry()
        state = State()
        state.__dict__.update(entry.__dict__)
        return state

    def lost(self, place, reason):
        super().lost(place, reason)
        self.fallen.add(place)

    def call(self, state, target, place, depth):
        if place in self.places and depth == 0:
            if place in state.made:  # a path that runs a place twice states nothing of it (§8.12)
                state.gone |= {place}
            state.made |= {place}
        super().call(state, target, place, depth)

    def vanished(self, state, before):
        """A value that a destroy or a remade region removed without a reason is lost, unless a copy of it is
        still held or a tuple has taken one."""
        held = {value[0] for value in state.live.values()} | {item[0] for item in state.taken}
        state.gone |= before - held

    def indirect(self, state, register):
        before = {value[0] for value in state.live.values()}
        super().indirect(state, register)
        self.vanished(state, before)

    def dynamic(self, state, place):
        before = {value[0] for value in state.live.values()}
        region = super().dynamic(state, place)
        self.vanished(state, before)
        return region

    def consume(self, state, base):
        if base in state.spent:  # removed and not recorded: where it went is not known
            state.gone |= {value[0] for at, value in state.live.items() if self.within(state, at, base)}
        saved, self.consumed = self.consumed, collections.defaultdict(set)
        try:
            super().consume(state, base)
        finally:
            new, self.consumed = self.consumed, saved
        state.taken |= {(place, *one) for place, items in new.items() for one in items}

    def leave(self, state, place, given):
        super().leave(state, place, given)
        self.judge(state, self.results.pop(place, {}))

    def run_off(self, state):
        super().run_off(state)
        state.gone |= self.fallen
        self.judge(state, {})

    def judge(self, state, here):
        """What one exit says of each place."""
        state.gone |= self.fallen
        taken, held = collections.defaultdict(set), collections.defaultdict(list)
        for item in state.taken:
            taken[item[0]].add(item[1:])
        for at, value in state.live.items():
            held[value[0]].append(at)
        for one in self.places:
            if one not in state.made:
                self.ends[one].add('notRun')
            elif one in state.gone or one in held and not (one in here and held[one] == [S.address('res')]):
                self.ends[one].add('lost')
            elif one in taken:
                self.ends[one] |= taken[one]
            else:
                self.ends[one].add('result' if one in here else 'lost')

    def claim(self, place):
        """(the keys of the row, the entries added to its evidence), or None."""
        if self.declined or self.over:
            return None
        ends = self.ends.get(place, set())
        taken = [end for end in ends if isinstance(end, tuple)]
        if not taken or 'lost' in ends or 'result' in ends \
                or len({(m[1], element, path) for _, m, element, path, _ in taken}) != 1:
            return None
        keys, evidence = self.slot_of(taken)
        if 'notRun' in ends:
            keys['slot']['conditional'] = True
        return keys, evidence
