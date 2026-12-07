import json
from pathlib import Path


FIXTURE = Path("tests/driver-cases/3474/suggestion-cases.json")


def cause(facts):
    if facts["home_full"] and not facts["eligible_overflow"]:
        return "home-full"
    if facts["primary_at_limit"] and all(facts["fallbacks_at_limit"]):
        return "fallback-exhausted"
    return None


def eligible(candidate, role):
    return (role in candidate["roles"] and not candidate["reserved"]
            and not candidate["disabled_by_owner"])


def rank(candidate):
    return (not candidate["installed_off"], candidate["proof"] != "verified", candidate["market_rank"])


def choice(candidate):
    return {
        "driver": candidate["driver"],
        "proof": candidate["proof"],
        "owner_action": "turn-on" if candidate["installed_off"] else "install",
    }


def replay(fixture, fault=None):
    failures = []
    for case in fixture["cases"]:
        prior = None
        role = case["role"]
        for launch in case["launches"]:
            active = cause(launch["facts"])
            actual = {"cards": [], "pings": 0, "installs": 0, "settings_changes": 0}
            if active and active != prior:
                candidates = sorted(fixture["candidates"], key=rank)
                pool = candidates[:3] if fault == "cap-before-eligibility" else candidates
                drivers = [choice(row) for row in pool if eligible(row, role)][:3]
                actual["cards"].append({
                    "kind": "driver-suggestion", "delivery": "scroll-only",
                    "cause": active, "role": role, "drivers": drivers,
                })
                if fault == "ping":
                    actual["cards"].clear()
                    actual["pings"] = 1
            if active or fault != "missing-reset":
                prior = active
            if actual != launch["expected_effects"]:
                failures.append(f"{case['id']}/{launch['id']}")
    return failures


def main():
    if not FIXTURE.is_file():
        raise SystemExit("Missing driver-suggestion decision cases.")
    fixture = json.loads(FIXTURE.read_text())
    failures = replay(fixture)
    if failures:
        raise SystemExit("Expected effects differ: " + ", ".join(failures))
    count = sum(len(case["launches"]) for case in fixture["cases"])
    print(f"{count} launch decisions match the public rules.")
    for fault, expected in fixture["failure_controls"].items():
        failures = replay(fixture, fault)
        if failures != expected:
            raise SystemExit(f"{fault}: expected rejections {expected}, got {failures}")
        print(f"{fault} rejected by {', '.join(failures)}")


if __name__ == "__main__":
    main()
