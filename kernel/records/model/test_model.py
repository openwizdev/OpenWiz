#!/usr/bin/env python3
import os
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import model


def run(*args):
    p = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'model.py'), *args],
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout.splitlines(), p.stderr


BREAKS = {
    'no-post-fence': {'P1', 'P4'},
    'older-only-fence': {'P2', 'P4'},
    'edit-stopped': {'P3'},
    'asking-not-claiming': {'P1', 'P2', 'P4'},
    'heartbeat-reopens': {'P5'},
}


def broken(lines):
    return {line.split()[1].rstrip(':') for line in lines if line.startswith('broken ')}


class CurrentRules(unittest.TestCase):
    def test_every_rule_holds_over_every_reachable_state(self):
        code, out, err = run()
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(len(out), 1, out)
        self.assertRegex(out[0], r'^ok: atomic writes, current rules: P1 to P5 hold over \d+ states$')


class BrokenVariants(unittest.TestCase):
    def test_each_variant_breaks_the_rule_it_drops(self):
        self.assertEqual(sorted(rule for rule, _ in model.VARIANTS.values()), sorted(model.RULES))
        self.assertEqual(set(BREAKS), set(model.VARIANTS))
        for variant, (rule, _) in model.VARIANTS.items():
            with self.subTest(variant=variant):
                code, out, err = run('--variant', variant)
                self.assertEqual((code, err), (1, ''), out)
                self.assertIn(rule, BREAKS[variant])
                self.assertEqual(broken(out), BREAKS[variant], out)
                self.assertFalse(any(line.startswith('vacuous') for line in out), out)
                self.assertTrue(any(line.startswith('  1. ') for line in out), out)


class SplitWrites(unittest.TestCase):
    def test_the_pinned_writers_read_then_write_order_loses_the_fence(self):
        code, out, err = run('--writes', 'split')
        self.assertEqual((code, err), (1, ''), out)
        self.assertEqual(broken(out), {'P1', 'P2', 'P3', 'P4', 'P5'}, out)

    def test_the_lost_release_needs_two_overlapping_wakes(self):
        saved = model.RUNS['split']
        try:
            model.RUNS['split'] = (1, 1)
            _, single, _ = model.check(model.Model(None, 'split'))
        finally:
            model.RUNS['split'] = saved
        _, overlapping, _ = model.check(model.Model(None, 'split'))
        self.assertEqual(set(single), {'P1', 'P2', 'P4'})
        self.assertEqual(set(overlapping), {'P1', 'P2', 'P3', 'P4', 'P5'})


class FixedWrites(unittest.TestCase):
    def test_the_fixed_write_order_holds_every_rule(self):
        code, out, err = run('--writes', 'fixed')
        self.assertEqual((code, err), (0, ''), out)
        self.assertEqual(len(out), 1, out)
        self.assertRegex(out[0], r'^ok: fixed writes, current rules: P1 to P5 hold over \d+ states$')

    def test_a_release_lost_under_a_failed_readback_breaks_p3(self):
        class NoRestoreOnFailure(model.Model):
            def readback_edit(self, notes, pending):
                if notes[pending[1]][1] != pending[2]:
                    return notes, None
                return super().readback_edit(notes, pending)
        _, found, _ = model.check(NoRestoreOnFailure(None, 'fixed'))
        self.assertEqual(set(found), {'P3', 'P5'})

    def test_the_fixed_order_without_its_edit_readback_breaks_again(self):
        class NoReadback(model.Model):
            def readback_edit(self, notes, pending):
                return notes, 'kept'
        _, found, _ = model.check(NoReadback(None, 'fixed'))
        self.assertEqual(set(found), {'P1', 'P2', 'P3', 'P4', 'P5'})


class Heartbeat(unittest.TestCase):
    def test_a_heartbeat_that_rewrites_working_reopens_a_done_note(self):
        code, out, err = run('--variant', 'heartbeat-reopens')
        self.assertEqual((code, err), (1, ''), out)
        self.assertEqual(broken(out), {'P5'}, out)
        self.assertIn('heartbeat', '\n'.join(out))

    def test_a_heartbeat_over_a_release_it_never_read_is_put_back(self):
        class NoReadback(model.Model):
            def readback_edit(self, notes, pending):
                return notes, 'kept'
        _, found, _ = model.check(NoReadback(None, 'fixed'))
        self.assertIn('P5', found)
        self.assertTrue(any('heartbeat' in step for step in found['P5']), found['P5'])


class NotVacuous(unittest.TestCase):
    def test_the_current_rules_meet_every_witness(self):
        _, found, seen = model.check(model.Model())
        self.assertEqual(found, {})
        self.assertEqual(seen, set(model.WITNESSES))

    def test_a_model_where_time_never_passes_misses_the_lapse_witness(self):
        class Frozen(model.Model):
            def steps(self, s):
                return (step for step in super().steps(s) if step[0] != 'time passes')
        _, found, seen = model.check(Frozen())
        self.assertEqual(found, {})
        self.assertNotIn('lapsed beside a newer holder', seen)


class FastCheck(unittest.TestCase):
    def test_check_stops_evaluating_witnesses_once_reachable_witnesses_are_seen(self):
        calls = 0
        original = model.witnesses

        def counted(notes):
            nonlocal calls
            calls += 1
            return original(notes)

        model.witnesses = counted
        try:
            states, found, seen = model.check(model.Model())
        finally:
            model.witnesses = original
        self.assertEqual(found, {})
        self.assertEqual(seen, set(model.WITNESSES))
        self.assertEqual(states, 20097)
        self.assertLess(calls, 500)

    def test_check_matches_steps_bfs_on_states_witnesses_and_traces(self):
        from collections import deque

        def reference(m):
            start = m.initial()
            parent = {start: None}
            queue = deque([start])
            broken_rules = {}
            seen = set()
            while queue and len(broken_rules) < len(model.RULES):
                s = queue.popleft()
                seen.update(model.witnesses(s[0]))
                for label, nxt, events in m.steps(s):
                    for rule in m.broken(nxt, events):
                        if rule not in broken_rules:
                            broken_rules[rule] = model.trace(parent, s) + [label]
                    if nxt not in parent:
                        parent[nxt] = (s, label)
                        queue.append(nxt)
            return len(parent), broken_rules, seen

        class NoReadback(model.Model):
            def readback_edit(self, notes, pending):
                return notes, 'kept'

        cases = [
            model.Model(None, 'atomic'),
            model.Model(None, 'split'),
            NoReadback(None, 'fixed'),
        ]
        for case in cases:
            with self.subTest(variant=case.variant, writes=case.writes, cls=type(case).__name__):
                self.assertEqual(model.check(case), reference(case))
        saved = model.RUNS['split']
        try:
            model.RUNS['split'] = (1, 1)
            case = model.Model(None, 'split')
            self.assertEqual(model.check(case), reference(case))
        finally:
            model.RUNS['split'] = saved


if __name__ == '__main__':
    unittest.main(verbosity=2)
