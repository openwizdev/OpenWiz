import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("release_gates", Path(__file__).with_name("gates.py"))
gates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gates)

TITLE = "0.2.0"
TRACKER = "repos/openwizdev/OpenWiz"
REPOSITORY = "https://api.github.com/" + TRACKER
PHASES = ("pre-candidate", "pre-ship", "post-ship")


def issue(number, state="closed", **fields):
    return {"number": number, "repository_url": REPOSITORY, "state": state,
            "state_reason": "completed" if state == "closed" else None, **fields}


def comment(body, login="openwiz[bot]", number=100):
    return {"id": number, "user": {"login": login}, "body": body}


class GateProof(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.report = self.folder / "report.json"
        self.report.write_text(json.dumps({
            "schema": "openwiz.release-check.v1", "version": TITLE, "status": "pass",
        }))
        self.unrelated = self.folder / "old-evidence.json"
        self.unrelated.write_text("an earlier run\n")
        self.records = {
            "milestones?state=all&per_page=100": [[{"title": TITLE, "number": 25}]],
            "issues?milestone=25&state=all&per_page=100": [[issue(1111, title="0.2.0 spec: synthetic")]],
            "issues/1111/sub_issues?per_page=100": [[issue(1112, body="## Done by\nSomeone.")]],
        }
        self.add_ticket(1112)
        self.add_ticket(3538, "Release check report: report.json")
        self.add_ticket(3539)
        self.add_ticket(3540)
        self.add_ticket(3542, "Video: https://example.com/recording")
        self.add_ticket(3560, "Driver release bar: pass", state="open")
        self.statuses = {"https://openwiz.dev/showcase/": (200, ""),
                         "https://openwiz.dev/changelog/": (200, "<h2>OpenWiz 0.2.0</h2>")}
        self.calls = []

    def add_ticket(self, number, evidence="launch-fleet: complete: synthetic verified receipt", state="closed"):
        self.records[f"issues/{number}"] = issue(number, state)
        self.records[f"issues/{number}/comments?per_page=100"] = [[comment(evidence)]]

    def gh(self, command, **kwargs):
        self.assertEqual(command[:4], ["gh", "api", "--method", "GET"])
        self.calls.append(command)
        endpoint = command[-1]
        self.assertTrue(endpoint.startswith(TRACKER + "/"))
        value = self.records[endpoint[len(TRACKER) + 1:]]
        if value is None:
            raise gates.ReadError("GitHub read failed")
        return json.dumps(value)

    def evaluate(self, phase="post-ship"):
        with patch.object(gates, "git_output", self.gh), patch.object(gates, "https_get", self.statuses.__getitem__):
            return {row["gate"]: row["status"] for row in gates.evaluate(TITLE, phase, self.folder)}

    def test_phases_and_end_to_end_receipts(self):
        for phase, candidate, changelog in zip(PHASES, ("deferred", "pass", "pass"),
                                               ("deferred", "deferred", "pass")):
            with self.subTest(phase=phase):
                rows = self.evaluate(phase)
                self.assertEqual(rows.get("release-candidate"), candidate)
                self.assertEqual(rows.get("changelog"), changelog)
                self.assertEqual(rows.get("live-1111-1112"), "pass")
                self.assertTrue(set(rows.values()) <= {"pass", "deferred"})

    def test_incomplete_read_does_not_hide_later_spec_and_retry_keeps_evidence(self):
        path = "issues?milestone=25&state=all&per_page=100"
        old = self.report.read_bytes()
        self.records[path] = [[issue(1111, title="0.2.0 spec: synthetic")], {"message": "incomplete"}]
        self.assertEqual(self.evaluate("pre-candidate").get("milestone-live-checks"), "unknown")
        self.records[path][1] = [issue(1211, title="0.2.0 spec: added later")]
        self.records["issues/1211/sub_issues?per_page=100"] = [[issue(1212, "open", body="## Done by\nSomeone.")]]
        self.add_ticket(1212, state="open")
        self.assertEqual(self.evaluate("pre-candidate").get("live-1211-1212"), "fail")
        self.add_ticket(1212)
        self.assertEqual(self.evaluate("pre-candidate").get("live-1211-1212"), "pass")
        self.assertEqual(self.report.read_bytes(), old)
        self.assertEqual(self.unrelated.read_text(), "an earlier run\n")


if __name__ == "__main__":
    unittest.main()
