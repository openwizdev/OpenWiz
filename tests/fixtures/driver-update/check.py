import argparse
from pathlib import Path
import sys

EXPECTED = Path(__file__).resolve().parent / 'expected'
LABEL = "synthetic snapshot"


def main():
    parser = argparse.ArgumentParser(description='Compare the driver update fixture state with its expected bytes.')
    parser.add_argument('install_root', type=Path)
    parser.add_argument('project_root', type=Path)
    args = parser.parse_args()
    files = (
        ('owner settings', 'install', args.install_root, 'state/owner-settings.json'),
        ('Roster', 'project', args.project_root, 'docs/agents/fleet.md'),
        ('host setting', 'project', args.project_root, 'docs/agents/host.md'),
    )
    refused = False
    for name, tree, root, path in files:
        try:
            matches = (EXPECTED / tree / path).read_bytes() == (root / path).read_bytes()
        except OSError:
            matches = False
        if not matches:
            print(f'{LABEL} mismatch: {name}', file=sys.stderr)
            refused = True
    return int(refused)


if __name__ == '__main__':
    sys.exit(main())
