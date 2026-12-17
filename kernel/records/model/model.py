#!/usr/bin/env python3
import argparse
import gc
from collections import deque
from functools import lru_cache
import sys

LEASE = 2
CLAIMING = ('working', 'asking')
RELEASED = ('done', 'stopped')
AGENTS = (('builder 1', 'builder'), ('builder 2', 'builder'), ('fleet', 'fleet'))
AGENT_KIND = tuple(k for _, k in AGENTS)
KINDS = frozenset(AGENT_KIND)
CLAIMING_SET = frozenset(CLAIMING)
RELEASED_SET = frozenset(RELEASED)
MAX_NOTES = 4
FIXED_NOTES = 3
RUNS = {'atomic': (1, 1, 1), 'split': (2, 1), 'fixed': (2, 1)}

RULES = {
    'P1': 'never two live holders: a claim write succeeded but its note does not hold the claim',
    'P2': 'a lapsed holder took the ticket back from a newer one',
    'P3': 'a release was lost',
    'P4': 'a claim is neither held, released nor lapsed: two live notes of one kind',
    'P5': 'a heartbeat reopened a final note: a done or stopped note went live',
}

VARIANTS = {
    'no-post-fence': ('P1', 'a new note posts over a live holder and never reads back'),
    'older-only-fence': ('P2', 'the edit fence stops a note only for an older holder, not a newer one'),
    'edit-stopped': ('P3', 'the fence lets an agent edit its stopped note back to live'),
    'asking-not-claiming': ('P4', 'the writer counts only working notes as claiming, not asking ones'),
    'heartbeat-reopens': ('P5', 'a heartbeat writes working on every beat, whatever its read showed'),
}


def kind(agent):
    return AGENT_KIND[agent]


def live(note):
    return note[1] in CLAIMING_SET and note[2] < LEASE


def holder(notes, k, claiming=CLAIMING):
    for i, n in enumerate(notes):
        if AGENT_KIND[n[0]] == k and n[1] in claiming and n[2] < LEASE:
            return i
    return None


def own(notes, agent):
    for i in range(len(notes) - 1, -1, -1):
        if notes[i][0] == agent:
            return i
    return None


def _aged(notes):
    if any(map(live, notes)):
        return tuple((a, st, min(age + 1, LEASE)) for a, st, age in notes)
    return None


def _newer_live(notes, i, agent):
    k = AGENT_KIND[agent]
    for note in notes[i + 1:]:
        if AGENT_KIND[note[0]] == k and live(note):
            return True
    return False


def _pending(run):
    return run is not None and run[0] in ('posted', 'edited')


@lru_cache(maxsize=256)
def _settled(runs):
    return not any(_pending(run) for rs in runs for run in rs)


@lru_cache(maxsize=MAX_NOTES)
def _edits(i):
    return tuple((state, f'edit note {i} to {state}') for state in CLAIMING + RELEASED)


def _duplicates(notes):
    counts = {}
    for note in notes:
        if live(note):
            k = AGENT_KIND[note[0]]
            counts[k] = counts.get(k, 0) + 1
    return ['P4' for count in counts.values() if count > 1]


def put(notes, i, agent, state):
    note = (agent, state, 0 if state in CLAIMING_SET else LEASE)
    return notes[:i] + (note,) + notes[i + 1:]


class Model:
    def __init__(self, variant=None, writes='atomic'):
        self.variant, self.writes = variant, writes
        self.claiming = ('working',) if variant == 'asking-not-claiming' else CLAIMING
        self.agents = AGENTS if writes == 'atomic' else AGENTS[:2]
        self.max_notes = FIXED_NOTES if writes == 'fixed' else MAX_NOTES

    def initial(self):
        return ((), tuple((None,) * n for n in RUNS[self.writes]))

    def read(self, notes, agent):
        mine = own(notes, agent)
        return mine, (None if mine is None else notes[mine][1]), holder(notes, kind(agent), self.claiming)

    def edit(self, view, notes, agent, i, state, beat=False):
        _, mine_state, h = view
        if mine_state == 'stopped' and self.variant != 'edit-stopped':
            return None
        if h is not None and h != i and not (self.variant == 'older-only-fence' and h > i):
            return None
        if self.writes == 'fixed' and state in CLAIMING_SET:
            return put(notes, i, agent, state), ('edited', i, state, notes[i], mine_state, beat)
        return put(notes, i, agent, state), None

    def heartbeat(self, view, notes, agent, i):
        state = 'working' if self.variant == 'heartbeat-reopens' else view[1]
        if state not in CLAIMING_SET:
            return None
        return self.edit(view, notes, agent, i, state, beat=True)

    def post(self, view, notes, agent, state):
        if self.variant != 'no-post-fence' and view[2] is not None:
            return None
        notes = notes + ((agent, state, 0),)
        return notes, (None if self.variant == 'no-post-fence' else len(notes) - 1)

    def readback(self, notes, i):
        h = holder(notes, kind(notes[i][0]), self.claiming)
        if h is not None and h < i:
            return put(notes, i, notes[i][0], 'stopped'), 'lost claim'
        return notes, 'kept'

    def readback_edit(self, notes, pending):
        _, i, state, was, mine_state, _ = pending
        if was[1] in RELEASED_SET and was[1] != mine_state and notes[i][1] in CLAIMING_SET:
            return put(notes, i, notes[i][0], was[1]), f'puts the {was[1]} back'
        if notes[i][1] != state:
            return notes, None
        if any(j != i and kind(n[0]) == kind(notes[i][0]) and live(n) for j, n in enumerate(notes)):
            return put(notes, i, notes[i][0], 'stopped'), 'lost claim'
        return notes, 'kept'

    def writes_for(self, view, notes, agent):
        mine, mine_state, _ = view
        if mine is not None:
            for state, label in _edits(mine):
                yield label, self.edit(view, notes, agent, mine, state), mine, state, False
            beat = self.heartbeat(view, notes, agent, mine)
            if beat is not None:
                yield f'heartbeat note {mine}', beat, mine, beat[0][mine][1], True
        if (mine is None or mine_state == 'stopped') and len(notes) < self.max_notes:
            for state in CLAIMING:
                yield f'post a {state} note', self.post(view, notes, agent, state), len(notes), state, False

    def steps(self, s):
        notes, runs = s
        if all(run is None for rs in runs for run in rs):
            aged = _aged(notes)
            if aged is not None:
                yield 'time passes', (aged, runs), []
        for agent, agent_runs in enumerate(runs):
            who = self.agents[agent][0]
            for r, run in enumerate(agent_runs):
                for suffix, (after, new), events in self.slot_steps(notes, agent, run):
                    updated = runs
                    if new is not run:
                        rs = agent_runs[:r] + (new,) + agent_runs[r + 1:]
                        updated = runs[:agent] + (rs,) + runs[agent + 1:]
                    yield f'{who} wake {r + 1}{suffix}', (after, updated), events

    def slot_steps(self, notes, agent, run):
        if self.writes == 'atomic':
            view = self.read(notes, agent)
        elif run is None:
            yield (' reads the ticket',
                   (notes, ('read', self.read(notes, agent))), [])
            return
        elif run[0] == 'read':
            view = run[1]
        elif run[0] == 'edited':
            after, how = self.readback_edit(notes, run[1])
            events = [('settled', agent, run[1], after, how is None)] + (
                [] if how is None else [('claimed', agent, run[1][1], notes, after)])
            yield (f' reads back note {run[1][1]}: {how or "not as written, fails"}',
                   (after, None), events)
            return
        else:
            after, how = self.readback(notes, run[1])
            yield (f' reads back note {run[1]}: {how}', (after, None),
                   [('claimed', agent, run[1], notes, after)])
            return
        for label, result, i, state, beat in self.writes_for(view, notes, agent):
            if result is None:
                continue
            after, pending = result
            done = None
            if pending is not None and self.writes == 'atomic':
                after, how = self.readback(after, pending)
                label += f', reads back: {how}'
            elif isinstance(pending, tuple):
                done = ('edited', pending)
            elif pending is not None:
                done = ('posted', pending)
            events = [] if isinstance(pending, tuple) else [('write', agent, i, state, view, notes, after, beat)]
            if state in CLAIMING_SET and done is None:
                events.append(('claimed', agent, i, notes, after))
            yield f': {label}', (after, done), events

    def broken(self, s, events):
        notes, runs = s
        found = self.event_broken(events)
        if _settled(runs):
            found.extend(_duplicates(notes))
        return found

    def event_broken(self, events):
        found = []
        for e in events:
            if e[0] == 'settled':
                _, agent, (_, i, state, was, mine_state, beat), after, failed = e
                if live(after[i]):
                    if beat and was[1] in RELEASED_SET:
                        found.append('P5')
                    if not failed and was[1] in CLAIMING_SET and was[2] >= LEASE and _newer_live(after, i, agent):
                        found.append('P2')
                    if was[1] == 'stopped' or (was[1] in RELEASED_SET and mine_state not in RELEASED_SET):
                        found.append('P3')
            elif e[0] == 'claimed':
                _, agent, i, before, after = e
                if after[i][1] in CLAIMING_SET and holder(after, kind(agent)) != i:
                    found.append('P1')
            else:
                _, agent, i, state, view, before, after, beat = e
                if state in CLAIMING_SET and i < len(before):
                    was = before[i]
                    if beat and was[1] in RELEASED_SET and live(after[i]):
                        found.append('P5')
                    if was[1] in CLAIMING_SET and was[2] >= LEASE and _newer_live(before, i, agent):
                        found.append('P2')
                    if was[1] == 'stopped' or (was[1] in RELEASED_SET and view[1] not in RELEASED_SET):
                        found.append('P3')
        return found


_BITS = 24
_MASK = (1 << _BITS) - 1


def check(model):
    if any(getattr(getattr(model, name, None), '__func__', None) is not getattr(Model, name)
           for name in ('steps', 'broken', 'event_broken')):
        return _check_generic(model)
    start = model.initial()
    notes, runs = start
    slots = [(a, r) for a, rs in enumerate(runs) for r in range(len(rs))]
    if len(slots) not in (2, 3) or any(run is not None for rs in runs for run in rs):
        return _check_generic(model, start)
    enabled = gc.isenabled()
    try:
        gc.disable()
        return _check_packed(model, notes, slots)
    finally:
        if enabled:
            gc.enable()


def _trace_packed(parent, key, slot, suffix, prefixes):
    labels = []
    while True:
        labels.append(prefixes[slot] + suffix)
        if parent[key] is None:
            return labels[::-1]
        key, slot, suffix = parent[key]


def _check_packed(model, initial, slots):
    prefixes = [f'{model.agents[a][0]} wake {r + 1}' for a, r in slots] + ['']
    fields = []
    for i, (agent, _) in enumerate(slots):
        shift = _BITS * (i + 1)
        fields.append((i, agent, shift, ~(_MASK | (_MASK << shift))))
    pending_mask = sum(1 << shift for _, _, shift, _ in fields)
    notes_ids, notes_by_id, duplicates, caches = {}, [], [], []
    run_ids, runs = {None: 0}, {0: None}

    def notes_id(notes):
        index = notes_ids.get(notes)
        if index is None:
            index = len(notes_ids)
            if index > _MASK:
                raise OverflowError('too many notes states')
            notes_ids[notes] = index
            notes_by_id.append(notes)
            duplicates.append(_duplicates(notes))
            if not atomic:
                caches.append([{} for _ in model.agents])
        return index

    def run_id(run):
        if run is None:
            return 0
        if run not in run_ids:
            index = (len(run_ids) << 1) | _pending(run)
            if index > _MASK:
                raise OverflowError('too many run states')
            run_ids[run] = index
            runs[index] = run
        return run_ids[run]

    atomic = model.writes == 'atomic'
    start = notes_id(initial)
    parent = {start: None}
    queue = deque([start])
    broken, seen, visited_notes = {}, set(), set()
    while queue and len(broken) < len(RULES):
        key = queue.popleft()
        n = key & _MASK
        if len(seen) < len(WITNESSES) and n not in visited_notes:
            visited_notes.add(n)
            seen.update(witnesses(notes_by_id[n]))
        if key == n:
            older = _aged(notes_by_id[n])
            if older is not None:
                nxt = notes_id(older)
                if duplicates[nxt] and 'P4' not in broken:
                    broken['P4'] = _trace_packed(parent, key, -1, 'time passes', prefixes)
                if nxt not in parent:
                    parent[nxt] = (key, -1, 'time passes')
                    queue.append(nxt)
        by_agent = [{} for _ in model.agents] if atomic else caches[n]
        for slot, agent, shift, clear in fields:
            run = (key >> shift) & _MASK
            cache = by_agent[agent]
            edges = cache.get(run)
            if edges is None:
                edges = cache[run] = [
                    (notes_id(after), run_id(new), suffix, model.event_broken(events))
                    for suffix, (after, new), events in model.slot_steps(notes_by_id[n], agent, runs[run])
                ]
            rest = key & clear
            for after, new, suffix, rules in edges:
                nxt = rest | after | (new << shift)
                if rules:
                    for rule in rules:
                        if rule not in broken:
                            broken[rule] = _trace_packed(parent, key, slot, suffix, prefixes)
                if duplicates[after] and not nxt & pending_mask and 'P4' not in broken:
                    broken['P4'] = _trace_packed(parent, key, slot, suffix, prefixes)
                if nxt not in parent:
                    parent[nxt] = (key, slot, suffix)
                    queue.append(nxt)
    return len(parent), broken, seen


def _check_generic(model, start=None):
    if start is None:
        start = model.initial()
    parent = {start: None}
    queue = deque([start])
    broken = {}
    seen = set()
    while queue and len(broken) < len(RULES):
        s = queue.popleft()
        if len(seen) < len(WITNESSES):
            seen.update(witnesses(s[0]))
        for label, nxt, events in model.steps(s):
            for rule in model.broken(nxt, events):
                if rule not in broken:
                    broken[rule] = trace(parent, s) + [label]
            if nxt not in parent:
                parent[nxt] = (s, label)
                queue.append(nxt)
    return len(parent), broken, seen


def trace(parent, s):
    labels = []
    while parent[s] is not None:
        s, label = parent[s]
        labels.append(label)
    return labels[::-1]


FLEET_WITNESS = 'a builder and the fleet hold at once'
WITNESSES = {
    'lapsed beside a newer holder': lambda n, h: any(
        x[1] in CLAIMING_SET and not live(x) and h.get(kind(x[0]), -1) > i for i, x in enumerate(n)),
    FLEET_WITNESS: lambda n, h: 'builder' in h and 'fleet' in h,
    'a second note of one agent holds': lambda n, h: any(
        i in h.values() and any(y[0] == x[0] for y in n[:i]) for i, x in enumerate(n)),
    'an asking note holds': lambda n, h: any(n[i][1] == 'asking' for i in h.values()),
    'a done note beside a holder': lambda n, h: any(
        x[1] == 'done' and kind(x[0]) in h for x in n),
}


def witnesses(notes):
    h = {k: holder(notes, k) for k in KINDS}
    h = {k: v for k, v in h.items() if v is not None}
    return {name for name, met in WITNESSES.items() if met(notes, h)}


def main(argv):
    p = argparse.ArgumentParser(description='Model-check the records v1 claim and lease rules.')
    p.add_argument('--variant', choices=sorted(VARIANTS), help='check a broken variant of the writer')
    p.add_argument('--writes', choices=sorted(RUNS), default='atomic',
                   help='atomic: each write re-reads in the same step (the rules as stated); '
                        'split: the pinned writer reads, then writes, with two wakes per agent; '
                        'fixed: split, with the #1441 writer reading back after each edit')
    args = p.parse_args(argv)
    model = Model(args.variant, args.writes)
    states, broken, seen = check(model)
    what = f'{args.writes} writes' + (f', variant {args.variant}' if args.variant else ', current rules')
    expected = set(WITNESSES) if len(model.agents) == len(AGENTS) else set(WITNESSES) - {FLEET_WITNESS}
    missed = sorted(expected - seen)
    for name in missed:
        print(f'vacuous: never reached: {name}')
    for rule in sorted(broken):
        print(f'broken {rule}: {RULES[rule]}')
        for n, label in enumerate(broken[rule], 1):
            print(f'  {n}. {label}')
    if broken or missed:
        return 1
    print(f'ok: {what}: P1 to P5 hold over {states} states')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
