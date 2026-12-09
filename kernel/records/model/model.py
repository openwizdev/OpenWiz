#!/usr/bin/env python3
import argparse
from collections import deque
import sys

LEASE = 2
CLAIMING = ('working', 'asking')
RELEASED = ('done', 'stopped')
CLAIMING_SET = frozenset(CLAIMING)
RELEASED_SET = frozenset(RELEASED)
ALL_STATES = CLAIMING + RELEASED
AGENTS = (('builder 1', 'builder'), ('builder 2', 'builder'), ('fleet', 'fleet'))
AGENT_NAMES = tuple(name for name, _ in AGENTS)
AGENT_KINDS = tuple(k for _, k in AGENTS)
MAX_NOTES = 4
FIXED_NOTES = 3
RUNS = {'atomic': (1, 1, 1), 'split': (2, 1), 'fixed': (2, 1)}
PACK_SHIFT = 20
PACK_LIMIT = 1 << PACK_SHIFT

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
    return AGENT_KINDS[agent]


def live(note):
    return note[1] in CLAIMING_SET and note[2] < LEASE


def holder(notes, k, claiming=CLAIMING_SET):
    for i, n in enumerate(notes):
        if AGENT_KINDS[n[0]] == k and n[1] in claiming and n[2] < LEASE:
            return i
    return None


def own(notes, agent):
    for i in range(len(notes) - 1, -1, -1):
        if notes[i][0] == agent:
            return i
    return None


def put(notes, i, agent, state):
    note = (agent, state, 0 if state in CLAIMING_SET else LEASE)
    return notes[:i] + (note,) + notes[i + 1:]


def _p4_broken(notes):
    if len(notes) < 2:
        return False
    seen = set()
    for n in notes:
        if n[1] in CLAIMING_SET and n[2] < LEASE:
            k = AGENT_KINDS[n[0]]
            if k in seen:
                return True
            seen.add(k)
    return False


def _has_pending(runs):
    for rs in runs:
        for run in rs:
            if run is not None and (run[0] == 'posted' or run[0] == 'edited'):
                return True
    return False


def _format_step(step):
    if isinstance(step, str):
        return step
    agent, wake, suffix = step
    return f'{AGENT_NAMES[agent]} wake {wake + 1}{suffix}'


class Model:
    def __init__(self, variant=None, writes='atomic'):
        self.variant, self.writes = variant, writes
        self.claiming = frozenset(('working',)) if variant == 'asking-not-claiming' else CLAIMING_SET
        self.agents = AGENTS if writes == 'atomic' else AGENTS[:2]
        self.max_notes = FIXED_NOTES if writes == 'fixed' else MAX_NOTES

    def initial(self):
        return ((), tuple((None,) * n for n in RUNS[self.writes]))

    def read(self, notes, agent):
        mine = own(notes, agent)
        return mine, (None if mine is None else notes[mine][1]), holder(notes, AGENT_KINDS[agent], self.claiming)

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
        h = holder(notes, AGENT_KINDS[notes[i][0]], self.claiming)
        if h is not None and h < i:
            return put(notes, i, notes[i][0], 'stopped'), 'lost claim'
        return notes, 'kept'

    def readback_edit(self, notes, pending):
        _, i, state, was, mine_state, _ = pending
        if was[1] in RELEASED_SET and was[1] != mine_state and notes[i][1] in CLAIMING_SET:
            return put(notes, i, notes[i][0], was[1]), f'puts the {was[1]} back'
        if notes[i][1] != state:
            return notes, None
        ak = AGENT_KINDS[notes[i][0]]
        for j, n in enumerate(notes):
            if j != i and AGENT_KINDS[n[0]] == ak and n[1] in CLAIMING_SET and n[2] < LEASE:
                return put(notes, i, notes[i][0], 'stopped'), 'lost claim'
        return notes, 'kept'

    def writes_for(self, view, notes, agent):
        mine, mine_state, _ = view
        if mine is not None:
            for state in ALL_STATES:
                yield f'edit note {mine} to {state}', self.edit(view, notes, agent, mine, state), mine, state, False
            beat = self.heartbeat(view, notes, agent, mine)
            if beat is not None:
                yield f'heartbeat note {mine}', beat, mine, beat[0][mine][1], True
        if (mine is None or mine_state == 'stopped') and len(notes) < self.max_notes:
            for state in CLAIMING:
                yield f'post a {state} note', self.post(view, notes, agent, state), len(notes), state, False

    def _slot_steps(self, notes, agent, run):
        if self.writes == 'atomic':
            view = self.read(notes, agent)
        elif run is None:
            yield ' reads the ticket', notes, ('read', self.read(notes, agent)), []
            return
        elif run[0] == 'read':
            view = run[1]
        elif run[0] == 'edited':
            after, how = self.readback_edit(notes, run[1])
            events = [('settled', agent, run[1], after, how is None)] + (
                [] if how is None else [('claimed', agent, run[1][1], notes, after)])
            yield f' reads back note {run[1][1]}: {how or "not as written, fails"}', after, None, events
            return
        else:
            after, how = self.readback(notes, run[1])
            yield f' reads back note {run[1]}: {how}', after, None, [('claimed', agent, run[1], notes, after)]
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
            yield f': {label}', after, done, events

    def steps(self, s):
        notes, runs = s
        idle = all(run is None for rs in runs for run in rs)
        if idle and any(n[1] in CLAIMING_SET and n[2] < LEASE for n in notes):
            yield 'time passes', (tuple((a, st, min(age + 1, LEASE)) for a, st, age in notes), runs), []
        for agent, agent_runs in enumerate(runs):
            who = AGENT_NAMES[agent]
            for r, run in enumerate(agent_runs):
                for suffix, after, done, events in self._slot_steps(notes, agent, run):
                    nxt_runs = runs if self.writes == 'atomic' else (
                        runs[:agent] + (agent_runs[:r] + (done,) + agent_runs[r + 1:],) + runs[agent + 1:])
                    yield f'{who} wake {r + 1}{suffix}', (after, nxt_runs), events

    def _event_rules(self, events):
        found = []
        for e in events:
            if e[0] == 'settled':
                _, agent, (_, i, state, was, mine_state, beat), after, failed = e
                if after[i][1] in CLAIMING_SET and after[i][2] < LEASE:
                    if beat and was[1] in RELEASED_SET:
                        found.append('P5')
                    if not failed and was[1] in CLAIMING_SET and was[2] >= LEASE:
                        ak = AGENT_KINDS[agent]
                        for j in range(i + 1, len(after)):
                            n = after[j]
                            if AGENT_KINDS[n[0]] == ak and n[1] in CLAIMING_SET and n[2] < LEASE:
                                found.append('P2')
                                break
                    if was[1] == 'stopped' or (was[1] in RELEASED_SET and mine_state not in RELEASED_SET):
                        found.append('P3')
            elif e[0] == 'claimed':
                _, agent, i, before, after = e
                if after[i][1] in CLAIMING_SET and holder(after, AGENT_KINDS[agent]) != i:
                    found.append('P1')
            else:
                _, agent, i, state, view, before, after, beat = e
                if state in CLAIMING_SET and i < len(before):
                    was = before[i]
                    if beat and was[1] in RELEASED_SET and after[i][1] in CLAIMING_SET and after[i][2] < LEASE:
                        found.append('P5')
                    if was[1] in CLAIMING_SET and was[2] >= LEASE:
                        ak = AGENT_KINDS[agent]
                        for j in range(i + 1, len(before)):
                            n = before[j]
                            if AGENT_KINDS[n[0]] == ak and n[1] in CLAIMING_SET and n[2] < LEASE:
                                found.append('P2')
                                break
                    if was[1] == 'stopped' or (was[1] in RELEASED_SET and view[1] not in RELEASED_SET):
                        found.append('P3')
        return found

    def broken(self, s, events):
        notes, runs = s
        found = self._event_rules(events)
        if not _has_pending(runs) and _p4_broken(notes):
            found.append('P4')
        return found


def _check_fast(model):
    writes = model.writes
    is_atomic = writes == 'atomic'
    target_witnesses = len(WITNESSES) if len(model.agents) == len(AGENTS) else len(WITNESSES) - 1
    total_rules = len(RULES)

    notes_to_id = {}
    id_to_notes = []
    p4_list = []
    tick_list = []
    seen_notes = []

    def intern_notes(notes):
        nid = notes_to_id.get(notes)
        if nid is not None:
            return nid
        nid = len(id_to_notes)
        notes_to_id[notes] = nid
        id_to_notes.append(notes)
        p4_list.append(_p4_broken(notes))
        tick_list.append(-2)
        seen_notes.append(False)
        return nid

    run_to_id = {None: 0}
    id_to_run = [None]
    run_pending = [False]

    def intern_run(run):
        rid = run_to_id.get(run)
        if rid is not None:
            return rid
        rid = len(id_to_run)
        if rid >= PACK_LIMIT:
            raise OverflowError('run table exceeded packed state key capacity')
        run_to_id[run] = rid
        id_to_run.append(run)
        run_pending.append(run[0] == 'posted' or run[0] == 'edited')
        return rid

    slot_meta = [(agent, r) for agent, count in enumerate(RUNS[writes]) for r in range(count)]
    n_slots = len(slot_meta)
    slot_cache = {}
    slot_steps = model._slot_steps
    event_rules = model._event_rules

    def slot_transitions(nid, agent, rid):
        key = (nid, agent, rid)
        cached = slot_cache.get(key)
        if cached is not None:
            return cached
        res = tuple(
            (intern_notes(after), 0 if is_atomic else intern_run(done), suffix, tuple(event_rules(events)))
            for suffix, after, done, events in slot_steps(id_to_notes[nid], agent, id_to_run[rid])
        )
        slot_cache[key] = res
        return res

    def tick_notes(nid):
        tnid = tick_list[nid]
        if tnid != -2:
            return tnid
        notes = id_to_notes[nid]
        if any(n[1] in CLAIMING_SET and n[2] < LEASE for n in notes):
            tnid = intern_notes(tuple((a, st, age + 1 if age < LEASE else LEASE) for a, st, age in notes))
        else:
            tnid = -1
        tick_list[nid] = tnid
        return tnid

    broken = {}
    seen = set()
    start_nid = intern_notes(())
    prev_idx = [-1]
    prev_step = [None]
    prev_idx_push = prev_idx.append
    prev_step_push = prev_step.append

    def build_trace(idx, last_step):
        labels = [_format_step(last_step)]
        while idx != 0:
            labels.append(_format_step(prev_step[idx]))
            idx = prev_idx[idx]
        labels.reverse()
        return labels

    if is_atomic:
        visited = {start_nid}
        queue = deque([(start_nid, 0)])
        visited_add = visited.add
        q_pop, q_push = queue.popleft, queue.append
        while queue and len(broken) < total_rules:
            nid, idx = q_pop()
            if len(seen) < target_witnesses and not seen_notes[nid]:
                seen_notes[nid] = True
                seen.update(witnesses(id_to_notes[nid]))
            tnid = tick_notes(nid)
            if tnid != -1:
                if p4_list[tnid] and 'P4' not in broken:
                    broken['P4'] = build_trace(idx, 'time passes')
                if tnid not in visited:
                    visited_add(tnid)
                    nidx = len(prev_idx)
                    prev_idx_push(idx)
                    prev_step_push('time passes')
                    q_push((tnid, nidx))
            for agent, w in slot_meta:
                for anid, _, suffix, rules in slot_transitions(nid, agent, 0):
                    if rules:
                        step = (agent, w, suffix)
                        for rule in rules:
                            if rule not in broken:
                                broken[rule] = build_trace(idx, step)
                    if p4_list[anid] and 'P4' not in broken:
                        broken['P4'] = build_trace(idx, (agent, w, suffix))
                    if anid not in visited:
                        visited_add(anid)
                        nidx = len(prev_idx)
                        prev_idx_push(idx)
                        prev_step_push((agent, w, suffix))
                        q_push((anid, nidx))
        return len(visited), broken, seen

    if n_slots == 3:
        s1, s2, s3 = PACK_SHIFT, PACK_SHIFT * 2, PACK_SHIFT * 3
        (a0, w0), (a1, w1), (a2, w2) = slot_meta
        visited = {start_nid << s3}
        queue = deque([(start_nid, 0, 0, 0, 0)])
        visited_add = visited.add
        q_pop, q_push = queue.popleft, queue.append

        while queue and len(broken) < total_rules:
            nid, r0, r1, r2, idx = q_pop()
            if len(seen) < target_witnesses and not seen_notes[nid]:
                seen_notes[nid] = True
                seen.update(witnesses(id_to_notes[nid]))
            if r0 == 0 and r1 == 0 and r2 == 0:
                tnid = tick_notes(nid)
                if tnid != -1:
                    if p4_list[tnid] and 'P4' not in broken:
                        broken['P4'] = build_trace(idx, 'time passes')
                    nkey = tnid << s3
                    if nkey not in visited:
                        visited_add(nkey)
                        nidx = len(prev_idx)
                        prev_idx_push(idx)
                        prev_step_push('time passes')
                        q_push((tnid, 0, 0, 0, nidx))

            r12, p12 = (r1 << s1) | r2, run_pending[r1] or run_pending[r2]
            for anid, nr0, suffix, rules in slot_transitions(nid, a0, r0):
                if rules:
                    for rule in rules:
                        if rule not in broken:
                            broken[rule] = build_trace(idx, (a0, w0, suffix))
                if p4_list[anid] and not (p12 or run_pending[nr0]) and 'P4' not in broken:
                    broken['P4'] = build_trace(idx, (a0, w0, suffix))
                nkey = (anid << s3) | (nr0 << s2) | r12
                if nkey not in visited:
                    visited_add(nkey)
                    nidx = len(prev_idx)
                    prev_idx_push(idx)
                    prev_step_push((a0, w0, suffix))
                    q_push((anid, nr0, r1, r2, nidx))

            r0_2, p02 = (r0 << s2) | r2, run_pending[r0] or run_pending[r2]
            for anid, nr1, suffix, rules in slot_transitions(nid, a1, r1):
                if rules:
                    for rule in rules:
                        if rule not in broken:
                            broken[rule] = build_trace(idx, (a1, w1, suffix))
                if p4_list[anid] and not (p02 or run_pending[nr1]) and 'P4' not in broken:
                    broken['P4'] = build_trace(idx, (a1, w1, suffix))
                nkey = (anid << s3) | r0_2 | (nr1 << s1)
                if nkey not in visited:
                    visited_add(nkey)
                    nidx = len(prev_idx)
                    prev_idx_push(idx)
                    prev_step_push((a1, w1, suffix))
                    q_push((anid, r0, nr1, r2, nidx))

            r01, p01 = (r0 << s2) | (r1 << s1), run_pending[r0] or run_pending[r1]
            for anid, nr2, suffix, rules in slot_transitions(nid, a2, r2):
                if rules:
                    for rule in rules:
                        if rule not in broken:
                            broken[rule] = build_trace(idx, (a2, w2, suffix))
                if p4_list[anid] and not (p01 or run_pending[nr2]) and 'P4' not in broken:
                    broken['P4'] = build_trace(idx, (a2, w2, suffix))
                nkey = (anid << s3) | r01 | nr2
                if nkey not in visited:
                    visited_add(nkey)
                    nidx = len(prev_idx)
                    prev_idx_push(idx)
                    prev_step_push((a2, w2, suffix))
                    q_push((anid, r0, r1, nr2, nidx))

        return len(visited), broken, seen

    start_slots = (0,) * n_slots
    visited = {(start_nid, start_slots)}
    queue = deque([(start_nid, start_slots, 0)])
    while queue and len(broken) < total_rules:
        nid, slots, idx = queue.popleft()
        if len(seen) < target_witnesses and not seen_notes[nid]:
            seen_notes[nid] = True
            seen.update(witnesses(id_to_notes[nid]))
        if not any(slots):
            tnid = tick_notes(nid)
            if tnid != -1:
                if p4_list[tnid] and 'P4' not in broken:
                    broken['P4'] = build_trace(idx, 'time passes')
                nxt = (tnid, slots)
                if nxt not in visited:
                    visited.add(nxt)
                    nidx = len(prev_idx)
                    prev_idx_push(idx)
                    prev_step_push('time passes')
                    queue.append((tnid, slots, nidx))
        for k, (agent, w) in enumerate(slot_meta):
            for anid, nrid, suffix, rules in slot_transitions(nid, agent, slots[k]):
                nslots = slots[:k] + (nrid,) + slots[k + 1:]
                if rules:
                    for rule in rules:
                        if rule not in broken:
                            broken[rule] = build_trace(idx, (agent, w, suffix))
                if p4_list[anid] and not any(run_pending[x] for x in nslots) and 'P4' not in broken:
                    broken['P4'] = build_trace(idx, (agent, w, suffix))
                nxt = (anid, nslots)
                if nxt not in visited:
                    visited.add(nxt)
                    nidx = len(prev_idx)
                    prev_idx_push(idx)
                    prev_step_push((agent, w, suffix))
                    queue.append((anid, nslots, nidx))
    return len(visited), broken, seen


def check(model):
    if type(model).steps is Model.steps and type(model).broken is Model.broken:
        return _check_fast(model)
    start = model.initial()
    parent = {start: None}
    queue = deque([start])
    broken = {}
    seen = set()
    seen_notes = set()
    target_witnesses = len(WITNESSES) if len(model.agents) == len(AGENTS) else len(WITNESSES) - 1
    while queue and len(broken) < len(RULES):
        s = queue.popleft()
        notes = s[0]
        if len(seen) < target_witnesses and notes not in seen_notes:
            seen_notes.add(notes)
            seen.update(witnesses(notes))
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
    h = {k: holder(notes, k) for _, k in AGENTS}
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
