#!/usr/bin/env python3
import re
import sys
from pathlib import Path

GUIDE = 'docs/loop-runners.md'
RUNNERS = ('Cloudroom', 'T3', 'cron', 'systemd', 'GitHub Actions')
REFUSALS = ('t3-cron', 't3-secrets', 'systemd-calendar', 'actions-timezone', 'actions-secrets', 'cf-check-timeout')
LINKS = ('https://github.com/openwizdev/OpenWiz/blob/v0.1.0/contracts/wizloops-cloudroom.v1.md',
         'https://github.com/openwizdev/OpenWiz/issues/3503')
LIVE = re.compile(r'(?i)\b(?:we|I) (?:ran|tested|observed|validated|verified)\b|\blive (?:run|test|validation|check)')
SECRET = re.compile(r'gh[pousr]_[A-Za-z0-9]{8,}|github_pat_|sk-[A-Za-z0-9]{8,}|-----BEGIN|[A-Z][A-Z0-9_]{3,}=\S')


def rows(text):
    table = {}
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip('|').split('|')]
        if line.startswith('|') and cells[0] in RUNNERS:
            if cells[0] in table:
                return None
            table[cells[0]] = cells[1:]
    return table


def sentences(text):
    prose = ' '.join(line for line in text.splitlines() if not line.startswith('|'))
    return re.split(r'(?<=[.!?])\s+', ' '.join(prose.split()))


def said(text, *words):
    return any(all(word in sentence for word in words) for sentence in sentences(text))


def check(text):
    failures = []
    table = rows(text)
    if table is None or tuple(table) != RUNNERS:
        failures.append(f'comparison table: want one row each for {", ".join(RUNNERS)}, in that order')
        table = table or {}
    for runner, cells in table.items():
        if len(cells) != 3 or not all(cells):
            failures.append(f'{runner} row: want Availability, What the host runs and What you choose, each filled')
        elif cells[0] != ('Shipped' if runner == 'Cloudroom' else 'Planned for 0.2.0'):
            failures.append(f'{runner} row: wrong availability {cells[0]!r}')
        elif not cells[2].startswith('Choose '):
            failures.append(f'{runner} row: the last cell does not say what the user chooses')
    claims = (
        ('opt-in selection', ('planned', 'explicit choice')),
        ('quiet check: Cloudroom starts no agent', ('Cloudroom', 'starts no agent', 'quiet')),
        ('quiet check: cron and systemd start no agent', ('cron and systemd', 'without starting an agent')),
        ('quiet T3 run still opens a session', ('quiet T3 run', 'opens a session')),
        ('T3 succeeded means dispatched only', ('`succeeded`', 'dispatched')),
        ('T3 completion is read from the session', ('session', 'result', 'finished')),
        ('explicit starter for cron and systemd', ('explicit starter',)),
        ('a missing starter is refused', ('refuses', 'missing starter')),
        ('managed marker', ('`[wizloop:<id>]`', 'managed')),
        ('unmanaged objects are left alone', ('unmanaged', 'left alone')),
        ('refusals carry a code and field', ('refusal code and field',)),
        ('secret names in the file, values on the host', ('secret names', 'secret values on the host')),
    )
    for name, words in claims:
        if not said(text, *words):
            failures.append(f'no sentence covers: {name} (wants {", ".join(words)})')
    actions = table.get('GitHub Actions', ['', '', ''])[-1]
    if 'UTC cron schedule' not in actions or 'explicitly opt in to UTC' not in actions:
        failures.append('GitHub Actions row: wants the UTC cron schedule and the explicit opt-in to UTC')
    for code in REFUSALS:
        if f'`{code}`' not in text:
            failures.append(f'refusal not named: {code}')
    for link in LINKS:
        if f']({link})' not in text:
            failures.append(f'link missing: {link}')
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith(('```', '~~~', '$ ')) or re.search(r'`(?:openwiz|room-cli|t3|crontab|systemctl|gh) [^`]*`', line):
            failures.append(f'{GUIDE}:{number}: a command example; the planned runners have no shipped command')
        if LIVE.search(line):
            failures.append(f'{GUIDE}:{number}: a claim of live validation')
        if SECRET.search(line):
            failures.append(f'{GUIDE}:{number}: looks like a secret value')
    return failures


def main(root):
    path = Path(root) / GUIDE
    if not path.is_file():
        print(f'Missing runner guide: {GUIDE}')
        return 1
    failures = check(path.read_text(encoding='utf-8'))
    for failure in failures:
        print(failure)
    print(f'{len(failures)} failure(s)')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else '.'))
