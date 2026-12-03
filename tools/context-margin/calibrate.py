import os
from pathlib import Path

MARGIN_FILE = Path(__file__).resolve().parents[2] / "contracts/context-window.v1.margin.json"


def public_samples():
    return ()


def count_claude(_key, _text):
    return None


def gpt_counter():
    return ("unmeasured", lambda _text: None)


def measure(_samples, _counters, _date):
    return {"schema": "openwiz.context-window-margin.v1",
            "families": {"claude": {"status": "unmeasured"}, "gpt": {"status": "unmeasured"}}}


def run(*, gpt_only, write):
    return measure((), {}, None)
