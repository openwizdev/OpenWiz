#!/usr/bin/env python3
import argparse
from http.client import HTTPException
import json
from pathlib import Path
import re
import subprocess
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


GATE_LISTS = Path(__file__).resolve().with_name("gates")
NUMBER = re.compile(r"[1-9][0-9]*")
REPOSITORY = re.compile(r"https://api\.github\.com/repos/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)")
SPEC = re.compile(r"(?:^|\s)spec:", re.I)
AUTHORS = {"jparker2006", "openwiz[bot]"}
PHASES = ("pre-candidate", "pre-ship", "post-ship")


class ReadError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ReadError(message)


def json_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate keys in JSON")
        result[key] = value
    return result


def parse(data):
    return json.loads(data, object_pairs_hook=json_object)


def gh_output(command):
    try:
        return subprocess.run(command, check=True, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60).stdout
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise ReadError("GitHub read failed") from error


def github(endpoint, paginated=False):
    command = ["gh", "api", "--method", "GET"]
    if paginated:
        command.extend(("--paginate", "--slurp"))
    try:
        value = parse(gh_output([*command, endpoint]))
    except (ValueError, UnicodeError) as error:
        raise ReadError("GitHub returned invalid JSON") from error
    if not paginated:
        require(isinstance(value, dict), "GitHub returned an incomplete object")
        return value
    require(isinstance(value, list) and value and all(isinstance(page, list) for page in value),
            "GitHub returned incomplete pages")
    rows = [row for page in value for row in page]
    require(all(isinstance(row, dict) for row in rows), "GitHub returned incomplete rows")
    return rows


class SameSiteRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, target):
        require(https_url(target) and urlsplit(request.full_url).netloc == urlsplit(target).netloc,
                "public page redirected outside its HTTPS host")
        return super().redirect_request(request, response, code, message, headers, target)


def https_get(url):
    require(https_url(url), "public page URL is not HTTPS")
    try:
        request = Request(url, headers={"User-Agent": "openwiz-release-gates"}, method="GET")
        with build_opener(SameSiteRedirect()).open(request, timeout=15) as response:
            body = response.read(2 * 1024 * 1024 + 1)
            require(len(body) <= 2 * 1024 * 1024, "public response exceeded the read limit")
            size = response.headers.get("Content-Length")
            require(size is None or (size.isdecimal() and int(size) == len(body)),
                    "public page response was incomplete")
            return response.status, body.decode("utf-8")
    except HTTPError as error:
        return error.code, ""
    except (OSError, HTTPException, UnicodeError) as error:
        raise ReadError("public page read failed") from error


def https_url(value):
    try:
        url = urlsplit(value)
        return url.scheme == "https" and bool(url.hostname) and url.username is None and not re.search(r"\s", value)
    except ValueError:
        return False


def issue_ref(row, default=None):
    number = row.get("number")
    require(type(number) is int and number > 0, "GitHub returned an invalid issue number")
    remote = REPOSITORY.fullmatch(str(row.get("repository_url")))
    require(remote or default, "GitHub returned an issue without its repository")
    return (remote[1] if remote else default), number


def issue_state(row):
    state, reason = row.get("state"), row.get("state_reason")
    require(state in ("open", "closed"), "GitHub returned an incomplete issue state")
    if state == "open":
        return "fail", "ticket is open"
    require(reason in ("completed", "not_planned", "duplicate"), "ticket closure reason is unreadable")
    return ("pass", "") if reason == "completed" else ("fail", "ticket was closed without completion")


def latest_record(endpoint, prefix):
    rows = github(f"{endpoint}/comments?per_page=100", paginated=True)
    ids = set()
    records = {}
    for row in rows:
        identity = row.get("id")
        user, body = row.get("user"), row.get("body")
        require(type(identity) is int and identity > 0 and identity not in ids
                and isinstance(user, dict) and isinstance(user.get("login"), str)
                and isinstance(body, str), "ticket comments are incomplete or duplicated")
        ids.add(identity)
        lines = body.strip().splitlines()
        if user["login"].lower() in AUTHORS and lines and lines[0].startswith(prefix):
            records[identity] = lines[0][len(prefix):].strip()
    require(records and records[max(records)], "required result is missing")
    return records[max(records)]


def ticket_status(endpoint, number, kind, version, evidence_root, issue=None):
    row = issue if issue is not None else github(endpoint)
    require(row.get("number") == number, "GitHub returned a different ticket")
    if kind != "driver":
        status, why = issue_state(row)
        if status != "pass":
            return status, why
    if kind == "completion":
        latest_record(endpoint, "launch-fleet: complete:")
    elif kind == "driver":
        recorded = latest_record(endpoint, "Driver release bar:")
        if recorded == "fail" or recorded.startswith("fail:"):
            return "fail", "recorded driver bar failed"
        require(recorded == "pass", "driver bar result is unreadable")
    elif kind == "video":
        require(https_url(latest_record(endpoint, "Video:")), "video link is missing or unreadable")
    elif kind == "report":
        recorded = latest_record(endpoint, "Release check report:")
        return report_status(recorded, evidence_root, version)
    return "pass", f"ticket #{number} has the required evidence"


def report_status(recorded, root, version):
    path = Path(recorded)
    require(re.fullmatch(r"(?:[A-Za-z0-9_-][A-Za-z0-9_.-]*/)*report\.json", recorded)
            and path.parts[-1] == "report.json", "report path is not a relative release report")
    try:
        root = root.resolve()
        report = root / path
        require(report.resolve() == report and report.is_file(), "release report is unavailable")
        data = parse(report.read_text(encoding="utf-8"))
    except (OSError, ValueError, RuntimeError) as error:
        raise ReadError("release report is unreadable") from error
    require(isinstance(data, dict) and data.get("schema") == "openwiz.release-check.v1"
            and data.get("version") == version and data.get("status") in ("pass", "fail"),
            "release report is incomplete or for a different version")
    return data["status"], "release check report"


def result(gate, phase, status, why):
    return {"gate": gate, "phase": phase, "status": status, "why": why}


def read_gate(gate, phase, selected, read):
    if PHASES.index(phase) > PHASES.index(selected):
        return result(gate, phase, "deferred", f"required from {phase}")
    try:
        status, why = read()
    except ReadError as error:
        status, why = "unknown", str(error)
    return result(gate, phase, status, why)


def is_person_ticket(body):
    fence = ""
    for line in body.splitlines():
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker and not fence:
            fence = marker[1]
        elif fence and re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", line):
            fence = ""
        elif not fence and re.fullmatch(r" {0,3}##[ \t]+Done by(?:[ \t]+#+)?[ \t]*", line):
            return True
    return False


def live_checks(repo, version, selected, overrides, explicit_tickets):
    milestones = github(f"repos/{repo}/milestones?state=all&per_page=100", paginated=True)
    require(all(isinstance(row.get("title"), str) for row in milestones), "milestone list is incomplete")
    found = [row.get("number") for row in milestones if row["title"] == version]
    require(len(found) == 1 and type(found[0]) is int and found[0] > 0, "version milestone is missing or ambiguous")
    issues = github(f"repos/{repo}/issues?milestone={found[0]}&state=all&per_page=100", paginated=True)
    seen = set()
    specs = []
    for row in issues:
        if "pull_request" in row:
            continue
        identity = issue_ref(row, default=repo)
        require(identity not in seen and isinstance(row.get("title"), str), "milestone issues are incomplete or duplicated")
        seen.add(identity)
        if SPEC.search(row["title"]):
            specs.append(identity)
    require(specs, "no specs found in the version milestone")

    rows = []
    discovered = 0
    for spec_repo, spec_id in sorted(specs):
        try:
            children = github(f"repos/{spec_repo}/issues/{spec_id}/sub_issues?per_page=100", paginated=True)
            seen = set()
            for child in children:
                identity = issue_ref(child)
                require(identity not in seen and isinstance(child.get("body"), str),
                        "spec sub-issues are incomplete or duplicated")
                seen.add(identity)
            for child in children:
                child_repo, number = issue_ref(child)
                if not is_person_ticket(child["body"]):
                    continue
                discovered += 1
                native = child_repo.lower() == repo.lower()
                if native and number in explicit_tickets:
                    continue
                phase = overrides.get(number, "pre-candidate") if native else "pre-candidate"
                name = f"live-{spec_id}-{number}" if native else f"live-{spec_id}-{child_repo}#{number}"
                rows.append(read_gate(name, phase, selected, lambda: ticket_status(
                    f"repos/{child_repo}/issues/{number}", number, "completion", version, None, issue=child)))
        except ReadError as error:
            rows.append(result(f"live-{spec_id}", "pre-candidate", "unknown", str(error)))
    require(rows or discovered, "no live checks found in the version milestone")
    return rows


def page_status(url, version=None):
    status, body = https_get(url)
    if status == 404:
        return "fail", "public page returned HTTP 404"
    require(status == 200, "public page could not be verified")
    if version:
        release_headings = re.findall(r'<article class="release"[^>]*>\s*<h2\b[^>]*>(.*?)</h2>', body, re.S)
        if not any(f"({version})" in re.sub(r"<[^>]*>", "", heading) for heading in release_headings):
            return "fail", "no public changelog release heading names the version"
    return "pass", "public page returned HTTP 200"


def evaluate(version, selected, evidence_root):
    try:
        config = parse((GATE_LISTS / f"{version}.json").read_text(encoding="utf-8"))
        require(tuple(config["phases"]) == PHASES, "release phases are unreadable")
        repo = config["repository"]
        require(REPOSITORY.fullmatch(f"https://api.github.com/repos/{repo}"), "gate repository is invalid")
        gates = config["gates"]
        require(gates and len({row["gate"] for row in gates}) == len(gates), "gate list is empty or duplicated")
        overrides = {number: phase for phase, tickets in config["live_check_phases"].items() for number in tickets}
        explicit = {row["ticket"] for row in gates if "ticket" in row}
        rows = []
        for gate in gates:
            name, phase, kind = gate["gate"], gate["phase"], gate["kind"]
            if kind == "milestone":
                try:
                    rows.extend(live_checks(repo, version, selected, overrides, explicit))
                except ReadError as error:
                    rows.append(result(name, phase, "unknown", str(error)))
            elif kind in ("page", "changelog"):
                rows.append(read_gate(name, phase, selected, lambda: page_status(
                    gate["url"], version if kind == "changelog" else None)))
            else:
                require(kind in ("driver", "video", "report", "completion"), "unexpected gate reader")
                number = gate["ticket"]
                require(NUMBER.fullmatch(str(number)), "gate ticket number is invalid")
                rows.append(read_gate(name, phase, selected, lambda: ticket_status(
                    f"repos/{repo}/issues/{number}", number, kind, version, evidence_root)))
        return rows
    except (OSError, ValueError, KeyError, TypeError, ReadError):
        return [result("gate-list", selected, "unknown", "version gate list is missing or invalid")]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read the release gates for the selected phase.")
    parser.add_argument("version")
    parser.add_argument("--phase", required=True, choices=PHASES)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
        parser.error("version must be a numeric release version")
    rows = evaluate(args.version, args.phase, Path.cwd())
    for row in rows:
        if args.json:
            print(json.dumps(row))
        else:
            suffix = f": {row['why']}" if row["status"] != "pass" else ""
            print(f"{row['gate']}: {row['status']}{suffix}")
    return int(any(row["status"] not in ("pass", "deferred") for row in rows))


if __name__ == "__main__":
    raise SystemExit(main())
