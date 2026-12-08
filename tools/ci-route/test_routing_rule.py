import copy
import importlib.util
import json
from pathlib import Path
import sys
import unittest

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
FIXTURES = HERE.parents[1] / "contracts" / "fixtures" / "ci-routing"
SPEC = importlib.util.spec_from_file_location("routing_rule", HERE / "routing_rule.py")
RULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(RULE)


def fixture(name):
    return json.loads((FIXTURES / (name + ".json")).read_text(encoding="utf-8"))


class DecisionTests(unittest.TestCase):
    deciding = False

    @classmethod
    def setUpClass(cls):
        sys.addaudithook(cls.reject_io)

    @classmethod
    def reject_io(cls, event, _arguments):
        if cls.deciding and (event == "open" or event.startswith(("os.", "socket.", "subprocess."))):
            raise AssertionError("routing decision attempted I/O: " + event)

    def decide(self, case):
        before = case["before"]
        type(self).deciding = True
        try:
            return RULE.decide(before["variables"], before["switches"], case["now"], case["read"])
        finally:
            type(self).deciding = False

    def assert_decision(self, case, refusal=None):
        expected = case["expect"]
        line = expected["record"]
        actual = self.decide(case)
        self.assertEqual(actual, {
            **expected,
            "reason": line.split(": ", 1)[1] if line else None,
            "refusal": refusal,
        })

    def test_every_normalized_fixture_without_io_or_mutation(self):
        refusals = {
            "unknown-variables": "unknown-variables",
            "unreadable-gh-error-all-jog": "gh-error",
            "unreadable-malformed-all-jog": "malformed",
            "unreadable-scope-normal": "scope",
            "unreadable-stale-normal": "stale",
        }
        for path in sorted(FIXTURES.glob("*.json")):
            with self.subTest(fixture=path.stem):
                case = fixture(path.stem)
                original = copy.deepcopy(case)
                self.assert_decision(case, refusals.get(path.stem))
                self.assertEqual(case, original)

    def test_queue_only_at_899_and_900_seconds(self):
        case = fixture("normal-stays-queue-only-read")
        job, = case["read"]["queued"]
        job["queued_seconds"] = 899
        self.assert_decision(case)
        job["queued_seconds"] = 900
        job["runner"] = "self-hosted"
        self.assert_decision(case)
        job["runner"] = "github-hosted"
        case["expect"] = fixture("normal-to-all-jog-queue")["expect"]
        self.assert_decision(case)

    def test_signal_priority_and_unlimited_billing(self):
        case = fixture("normal-to-all-jog-queue")
        usage = case["read"]
        usage["spending"] = {"spent_cents": 10000, "limit_cents": 10000}
        usage["minutes"] = {"used": 50000, "included": 50000}
        minutes = fixture("normal-to-all-jog-minutes")["expect"]
        case["expect"] = minutes
        self.assert_decision(case)

        usage["minutes"]["included"] = 0
        case["expect"] = {
            **minutes,
            "record": "2026-12-14T09:30:00Z ci-routing normal -> all-jog: spending limit reached",
        }
        self.assert_decision(case)

        case["expect"] = fixture("normal-to-all-jog-queue")["expect"]
        for no_limit in (0, None):
            with self.subTest(limit=no_limit):
                usage["spending"]["limit_cents"] = no_limit
                self.assert_decision(case)

    def test_bad_usage_cannot_move_either_state(self):
        for name, bad in [
            ("missing queue", {"ok": True, "period": "2026-12", "minutes": None, "spending": None}),
            ("boolean counter", {"minutes": {"used": True, "included": 1}}),
            ("negative counter", {"spending": {"spent_cents": 1, "limit_cents": -1}}),
            ("non-object job", {"queued": [None]}),
            ("bad queue duration", {"queued": [{
                "runner": "github-hosted", "reason": "minutes", "system": "linux", "queued_seconds": "900",
            }]}),
            ("unknown failure cause", {"ok": False, "cause": "unrecognized"}),
        ]:
            for fixture_name in ("unreadable-scope-normal", "unreadable-gh-error-all-jog"):
                with self.subTest(usage=name, state=fixture_name):
                    case = fixture(fixture_name)
                    if "ok" not in bad:
                        case["read"] = {
                            "ok": True, "period": case["now"][:7],
                            "minutes": {"used": 50000, "included": 50000}, "spending": None,
                            "queued": [], **bad,
                        }
                    else:
                        case["read"] = bad
                    self.assert_decision(case, "malformed")

    def test_unset_or_empty_variables_use_the_fallbacks(self):
        case = fixture("normal-stays-with-room")
        case["before"]["variables"] = {"OPENWIZ_PRIVATE_RUNS_ON": ""}
        self.assert_decision(case)

    def test_reset_uses_newest_jog_switch_and_allows_empty_history(self):
        case = fixture("all-jog-to-normal-after-reset")
        case["before"]["switches"] = []
        self.assert_decision(case)

        case["before"]["switches"] = [
            "2027-01-01T00:00:00Z ci-routing normal -> all-jog: spending limit reached",
            "2026-12-14T09:30:00Z ci-routing normal -> all-jog: jobs queued for a limit",
        ]
        case["expect"] = {
            "state": "all-jog", "variables": case["before"]["variables"], "record": None,
        }
        self.assert_decision(case)

    def test_bad_time_or_history_cannot_reset_jog(self):
        case = fixture("all-jog-to-normal-after-reset")
        case["expect"] = {
            "state": "all-jog", "variables": case["before"]["variables"], "record": None,
        }
        case["before"]["switches"] = ["2026-12-33T09:30:00Z ci-routing normal -> all-jog: jobs queued for a limit"]
        self.assert_decision(case, "malformed")
        case["before"]["switches"] = []
        case["now"] = "2027-01-01T24:00:00Z"
        self.assert_decision(case, "malformed")


if __name__ == "__main__":
    unittest.main(verbosity=2)
