#!/usr/bin/env python3
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_guide import GUIDE, check

MUTANTS = (
    ('a runner row is gone', '| systemd | Planned', '| launchd | Planned', 'comparison table'),
    ('a planned runner reads as shipped', '| T3 | Planned for 0.2.0 |', '| T3 | Shipped |', 'T3 row: wrong availability'),
    ('the opt-in is gone', 'each requires an explicit choice', 'each is picked for you', 'opt-in selection'),
    ('the T3 quiet session is gone', 'A quiet T3 run still opens a session.', 'A quiet T3 run does nothing.', 'quiet T3 run'),
    ('succeeded reads as finished', 'tells you the task was dispatched', 'tells you the agent finished', 'succeeded means dispatched'),
    ('the starter rule is gone', 'Apply refuses a missing starter.', 'Apply picks a starter.', 'missing starter is refused'),
    ('the UTC opt-in is gone', 'explicitly opt in to UTC so', 'expect UTC so', 'explicit opt-in to UTC'),
    ('unmanaged objects are touched', 'are unmanaged and left\nalone', 'are unmanaged and\nremoved', 'unmanaged objects'),
    ('a refusal is unnamed', '`actions-secrets`', 'a refusal', 'refusal not named: actions-secrets'),
    ('a link is gone', 'issues/3503)', 'issues/3504)', 'link missing'),
    ('a command example', 'Apply refuses a missing starter.', 'Apply refuses a missing starter. Run `openwiz loop apply --runner cron`.', 'a command example'),
    ('a live claim', 'A quiet check prints nothing.', 'We tested a quiet check on a live host.', 'live validation'),
    ('a secret value', 'keep secret values on the\nhost', 'keep secret values on the\nhost, like API_TOKEN=abc123', 'secret value'),
)


def main(root):
    text = (Path(root) / GUIDE).read_text(encoding='utf-8')
    wrong = 0
    if check(text):
        print('the unchanged guide fails; run check_guide.py first')
        return 1
    for name, old, new, want in MUTANTS:
        if text.count(old) != 1:
            print(f'STALE {name}: the guide has {text.count(old)} of {old!r}, want 1')
            wrong += 1
            continue
        failures = check(text.replace(old, new))
        caught = [failure for failure in failures if want in failure]
        if len(caught) != 1:
            print(f'MISSED {name}: want one failure with {want!r}, got {failures}')
            wrong += 1
        else:
            print(f'caught {name}: {caught[0]}')
    print(f'{len(MUTANTS) - wrong} of {len(MUTANTS)} planted breaks caught')
    return 1 if wrong else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '.'))
