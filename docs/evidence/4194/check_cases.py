import sys
from pathlib import Path

repo, wiz = Path(sys.argv[1]), Path(sys.argv[2])
cid, skill, category = sys.argv[3], sys.argv[4], sys.argv[5]
sys.path.insert(0, str(repo / 'tools/skills-eval'))
import eval as E

read0, lst0 = E.snapshot('HEAD')


def read(p):
    if p == '.claude-plugin/plugin.json' or p.startswith('skills/'):
        f = wiz / p
        try:
            return f.read_text() if f.is_file() else None
        except (OSError, UnicodeDecodeError):
            return None
    return read0(p)


def lst(prefix):
    if prefix.startswith('skills/'):
        base = wiz / prefix
        return [str(f.relative_to(wiz)) for f in base.rglob('*') if f.is_file()] if base.exists() else []
    return lst0(prefix)


errs, cases, cov = E.check(read, lst)
for e in errs:
    print('FAIL', e)
print(f"{'PASS' if not errs else 'FAIL'}: {len(cases)} cases, {len(errs)} problems")
mine = [e for e in errs if e.startswith((cid + ':', cid + '.', 'provenance cases', 'case privacy'))
        or e.startswith(f'{skill}: no {category} case')]
loaded = [c for c in cases if c.get('id') == cid]
covered = cid in cov.get(skill, {}).get(category, [])
for e in mine:
    print('CASE', e)
ok = len(loaded) == 1 and not mine and covered
print(f"{cid}: {'ok' if ok else 'FAIL'} (loaded {len(loaded)}, own problems {len(mine)}, {skill} {category} covered {covered})")
sys.exit(0 if ok else 1)
