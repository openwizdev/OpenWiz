from datetime import datetime
import re


PUBLIC = "OPENWIZ_RUNS_ON"
PRIVATE = "OPENWIZ_PRIVATE_RUNS_ON"
HOSTED = "ubuntu-24.04"
JOG = "jog-4vcpu"
NORMAL = "normal"
ALL_JOG = "all-jog"
REASONS = {
    "minutes": "included minutes used up",
    "spending": "spending limit reached",
    "queue": "jobs queued for a limit",
    "reset": "billing period reset with room",
    "forced": "forced by the owner",
}
REFUSALS = ("gh-error", "scope", "malformed", "stale")
QUEUE_LIMIT_REASONS = ("minutes", "spending", "concurrency")
UTC_SHAPE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
RECORD = re.compile(
    rf"(?P<at>{UTC_SHAPE}) ci-routing (?P<before>normal|all-jog) -> "
    r"(?P<after>normal|all-jog): (?P<reason>[a-z][a-z ]+[a-z])"
)
PERIOD = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


def _state(variables):
    if not isinstance(variables, dict) or variables.get(PRIVATE, "") not in ("", JOG):
        return None
    public = variables.get(PUBLIC, "")
    if public in ("", HOSTED):
        return NORMAL
    return ALL_JOG if public == JOG else None


def _result(state, *, before=None, now=None, reason=None, refusal=None):
    variables = None if state is None else {PUBLIC: HOSTED if state == NORMAL else JOG, PRIVATE: JOG}
    record = None if reason is None else f"{now} ci-routing {before} -> {state}: {reason}"
    return {"state": state, "variables": variables, "reason": reason, "record": record, "refusal": refusal}


def _utc(value):
    if not isinstance(value, str) or re.fullmatch(UTC_SHAPE, value) is None:
        return False
    try:
        datetime.fromisoformat(value[:-1])
    except ValueError:
        return False
    return True


def _count(value):
    return type(value) is int and value >= 0


def _amounts(row, used, limit, *, unlimited=False):
    if row is None:
        return True
    return (isinstance(row, dict) and row.keys() == {used, limit}
            and _count(row[used]) and (_count(row[limit]) or (unlimited and row[limit] is None)))


def _job(row):
    return (isinstance(row, dict) and row.keys() == {"runner", "system", "reason", "queued_seconds"}
            and all(isinstance(row[key], str) and row[key] for key in ("runner", "system", "reason"))
            and _count(row["queued_seconds"]))


def _usage_refusal(usage, period):
    if not isinstance(usage, dict):
        return "malformed"
    if usage.get("ok") is False and usage.keys() == {"ok", "cause"} and usage["cause"] in REFUSALS:
        return usage["cause"]
    if usage.get("ok") is not True or usage.keys() != {"ok", "period", "minutes", "spending", "queued"}:
        return "malformed"
    read_period = usage["period"]
    if not isinstance(read_period, str) or PERIOD.fullmatch(read_period) is None:
        return "malformed"
    if not (_amounts(usage["minutes"], "used", "included")
            and _amounts(usage["spending"], "spent_cents", "limit_cents", unlimited=True)
            and isinstance(usage["queued"], list) and all(_job(row) for row in usage["queued"])):
        return "malformed"
    return "stale" if read_period != period else None


def _limit(usage):
    minutes = usage["minutes"]
    if minutes is not None and 0 < minutes["included"] <= minutes["used"]:
        return "minutes"
    spending = usage["spending"]
    if spending is not None and spending["limit_cents"] and spending["spent_cents"] >= spending["limit_cents"]:
        return "spending"
    if any(job["runner"] == "github-hosted" and job["reason"] in QUEUE_LIMIT_REASONS
           and job["queued_seconds"] >= 900 for job in usage["queued"]):
        return "queue"
    return None


def _latest_jog_month(switches):
    if not isinstance(switches, (list, tuple)):
        return None
    latest = ""
    for line in switches:
        match = RECORD.fullmatch(line) if isinstance(line, str) else None
        if (match is None or not _utc(match["at"]) or match["before"] == match["after"]
                or match["reason"] not in REASONS.values()):
            return None
        if match["after"] == ALL_JOG:
            latest = max(latest, match["at"][:7])
    return latest


def decide(variables, switches, now, usage):
    state = _state(variables)
    if state is None:
        return _result(None, refusal="unknown-variables")
    if not _utc(now):
        return _result(state, refusal="malformed")
    refusal = _usage_refusal(usage, now[:7])
    if refusal:
        return _result(state, refusal=refusal)

    limit = _limit(usage)
    if state == NORMAL and limit:
        return _result(ALL_JOG, before=state, now=now, reason=REASONS[limit])
    if state == ALL_JOG and limit is None:
        last_jog_month = _latest_jog_month(switches)
        if last_jog_month is None:
            return _result(state, refusal="malformed")
        if usage["period"] > last_jog_month:
            return _result(NORMAL, before=state, now=now, reason=REASONS["reset"])
    return _result(state)
