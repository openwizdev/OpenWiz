from contextlib import redirect_stdout
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from threading import Thread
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
                         "https://openwiz.dev/changelog/": (200, '<article class="release"><h2>OpenWiz (<small>0.2.0</small>)</h2></article>')}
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
        with patch.object(gates, "gh_output", self.gh), patch.object(gates, "https_get", self.statuses.__getitem__):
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

    def test_public_page_cli_uses_product_agent_and_retries_incomplete_reads(self):
        pages = {"/showcase/": b"Showcase",
                 "/changelog/": b'<article class="release"><h2>OpenWiz (0.2.0)</h2></article>'}
        incomplete = True

        class PageServer(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                pass

            def do_GET(self):
                if self.headers.get("User-Agent") != "openwiz-release-gates":
                    self.send_error(403)
                    return
                body = pages[self.path]
                self.send_response(200)
                self.send_header("Content-Length", str(len(body) + int(incomplete)))
                self.end_headers()
                self.wfile.write(body)

        with HTTPServer(("127.0.0.1", 0), PageServer) as server:
            worker = Thread(target=server.serve_forever)
            worker.start()
            try:
                local = f"http://127.0.0.1:{server.server_port}"
                config = (gates.GATE_LISTS / f"{TITLE}.json").read_text()
                (self.folder / f"{TITLE}.json").write_text(config.replace("https://openwiz.dev", local))
                report = self.report.read_bytes()
                unrelated = self.unrelated.read_bytes()
                real_https_url = gates.https_url
                local_pages = {local + path for path in pages}
                with (
                    patch.object(gates, "GATE_LISTS", self.folder),
                    patch.object(gates, "gh_output", self.gh),
                    patch.object(gates, "https_url", lambda url: url in local_pages or real_https_url(url)),
                    patch.object(Path, "cwd", return_value=self.folder),
                ):
                    for incomplete in (True, False):
                        output = io.StringIO()
                        with redirect_stdout(output):
                            code = gates.main([TITLE, "--phase", "post-ship", "--json"])
                        rows = {row["gate"]: row for row in map(json.loads, output.getvalue().splitlines())}
                        for name in ("public-showcase", "changelog"):
                            with self.subTest(gate=name, incomplete=incomplete):
                                self.assertEqual(rows[name]["status"], "unknown" if incomplete else "pass")
                                if incomplete:
                                    self.assertEqual(rows[name]["why"], "public page response was incomplete")
                        self.assertEqual(code, int(incomplete))
                        self.assertEqual(self.report.read_bytes(), report)
                        self.assertEqual(self.unrelated.read_bytes(), unrelated)
            finally:
                server.shutdown()
                worker.join()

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
        self.records["issues/1211/sub_issues?per_page=100"][0][0].update(issue(1212))
        self.assertEqual(self.evaluate("pre-candidate").get("live-1211-1212"), "pass")
        self.assertEqual(self.report.read_bytes(), old)
        self.assertEqual(self.unrelated.read_text(), "an earlier run\n")

    def test_required_evidence_fail_and_unknown(self):
        for route, fail, unknown, name in [
            ("issues/3539", issue(3539, "open"), None, "clean-macos"),
            ("issues/3540", issue(3540, "open"), None, "clean-linux"),
            ("issues/3542", issue(3542, "open"), None, "launch-video"),
            ("issues/3538", issue(3538, "open"), None, "release-candidate"),
            ("issues/3560/comments?per_page=100", [[comment("Driver release bar: fail")]], None, "driver-bar"),
            ("issues/1111/sub_issues?per_page=100",
             [[issue(1112, "open", body="## Done by\nSomeone.")]],
             [[issue(1112, body="## Done by\nSomeone.", state_reason=None)]], "live-1111-1112"),
        ]:
            good = self.records[route]
            for value, expected in ((fail, "fail"), (unknown, "unknown")):
                with self.subTest(gate=name, status=expected):
                    self.records[route] = value
                    self.assertEqual(self.evaluate().get(name), expected)
            self.records[route] = good

        for url, name, fail in (
            ("https://openwiz.dev/showcase/", "public-showcase", (404, "")),
            ("https://openwiz.dev/changelog/", "changelog", (200, '<article class="release"><h2>OpenWiz (0.2.01)</h2></article><!-- (0.2.0) -->')),
        ):
            good = self.statuses[url]
            for response, expected in ((fail, "fail"), ((503, ""), "unknown")):
                with self.subTest(gate=name, status=expected):
                    self.statuses[url] = response
                    self.assertEqual(self.evaluate().get(name), expected)
            self.statuses[url] = good

    def test_duplicate_and_untrusted_receipts_cannot_pass(self):
        route = "issues/1112/comments?per_page=100"
        self.records[route] = [[comment("launch-fleet: complete: synthetic", login="synthetic-outsider")]]
        self.assertEqual(self.evaluate()["live-1111-1112"], "unknown")
        self.records[route].append([comment("launch-fleet: complete: synthetic")])
        self.assertEqual(self.evaluate()["live-1111-1112"], "unknown")
        self.records[route][1][0]["id"] += 1
        self.assertEqual(self.evaluate()["live-1111-1112"], "pass")

    def test_examples_of_done_by_do_not_create_live_gates(self):
        route = "issues/1111/sub_issues?per_page=100"
        self.records[route][0].extend([
            issue(1113, "open", body="An example:\n\n    ## Done by\n"),
            issue(1114, "open", body="An example:\n\n```md\n## Done by\n```"),
        ])
        rows = self.evaluate("pre-candidate")
        self.assertNotIn("live-1111-1113", rows)
        self.assertNotIn("live-1111-1114", rows)
        self.assertEqual(rows["live-1111-1112"], "pass")

    def test_later_live_checks_stay_visible_and_do_not_read_future_receipts(self):
        ids = (3903, 3544, 3882, 3925, 3939)
        route = "issues/1111/sub_issues?per_page=100"
        self.records[route][0].extend(issue(n, "open", body="## Done by\nSomeone.") for n in ids)
        for phase, expected in zip(PHASES, [
            ("deferred",) * 5, ("fail",) + ("deferred",) * 4, ("fail",) * 5,
        ]):
            rows = self.evaluate(phase)
            with self.subTest(phase=phase):
                self.assertEqual(tuple(rows[f"live-1111-{n}"] for n in ids), expected)
        self.assertFalse(any("issues/3544/comments" in command[-1] for command in self.calls))

    def test_report_requires_current_complete_evidence(self):
        original = self.report.read_text()
        for contents, expected in [
            (original.replace('"pass"', '"fail"'), "fail"),
            (original.replace(TITLE, "0.2.1"), "unknown"),
            ('{"status":"pass"}', "unknown"),
            (original.replace('"status"', '"status":"fail","status"'), "unknown"),
        ]:
            self.report.write_text(contents)
            self.assertEqual(self.evaluate()["release-candidate"], expected)
        self.report.write_text(original)
        self.records["issues/3538/comments?per_page=100"] = [[comment("Release check report: ../report.json")]]
        self.assertEqual(self.evaluate()["release-candidate"], "unknown")

    def test_github_cli_refuses_writes_and_retry_keeps_existing_files(self):
        fixture = self.folder / "api.json"
        calls = self.folder / "calls.jsonl"
        gh = self.folder / "gh"
        gh.write_text(f"#!{sys.executable}\n" + r"""
import json, os, sys
from pathlib import Path
from threading import Thread
args = sys.argv[1:]
with Path(os.environ["FIXTURE_CALLS"]).open("a") as log:
    log.write(json.dumps(args) + "\n")
if args[:3] != ["api", "--method", "GET"]:
    sys.exit(81)
endpoint = args[-1].removeprefix("repos/openwizdev/OpenWiz/")
data = json.loads(Path(os.environ["FIXTURE_API"]).read_text()).get(endpoint)
if data is None:
    sys.exit(82)
print(json.dumps(data))
""")
        gh.chmod(0o700)
        env = {
            "PATH": str(self.folder) + os.pathsep + os.environ["PATH"],
            "FIXTURE_API": str(fixture), "FIXTURE_CALLS": str(calls),
        }
        old = self.report.read_bytes()
        route = "issues/1112/comments?per_page=100"
        receipt = self.records[route]
        for pages, why in (
            (None, "GitHub read failed"),
            ([*receipt, None], "GitHub returned incomplete pages"),
            (receipt, ""),
        ):
            self.records[route] = pages
            fixture.write_text(json.dumps(self.records))
            output = io.StringIO()
            with (
                patch.dict(os.environ, env),
                patch.object(gates, "https_get", self.statuses.__getitem__),
                patch.object(Path, "cwd", return_value=self.folder),
                redirect_stdout(output),
            ):
                self.assertEqual(gates.main([TITLE, "--phase", "pre-ship", "--json"]), 1 if why else 0)
            rows = {row["gate"]: row for row in map(json.loads, output.getvalue().splitlines())}
            live_check = rows["live-1111-1112"]
            self.assertEqual(live_check["status"], "unknown" if why else "pass")
            if why:
                self.assertEqual(live_check["why"], why)
            self.assertEqual(rows["release-candidate"]["status"], "pass")
            self.assertEqual(self.report.read_bytes(), old)
            self.assertEqual(self.unrelated.read_text(), "an earlier run\n")
        requests = [json.loads(line) for line in calls.read_text().splitlines()]
        self.assertTrue(all(call[:3] == ["api", "--method", "GET"] for call in requests))
        self.assertEqual(sum(call[-1].endswith(route) for call in requests), 3)

    def test_cli_prints_json_lines_and_returns_nonzero_for_required_failures(self):
        cases = (("pass", 0), ("fail", 1), ("unknown", 1), ("deferred", 0))
        for status, expected in cases:
            output = io.StringIO()
            row = {"gate": "synthetic", "phase": "pre-ship", "status": status, "why": "synthetic"}
            with patch.object(gates, "evaluate", return_value=[row, {**row, "gate": "second"}]), redirect_stdout(output):
                code = gates.main([TITLE, "--phase", "pre-ship", "--json"])
            self.assertEqual(code, expected)
            self.assertEqual([json.loads(line) for line in output.getvalue().splitlines()],
                             [row, {**row, "gate": "second"}])


if __name__ == "__main__":
    unittest.main()
