#!/usr/bin/env python3
import functools
import importlib.util
import os
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
SKILLS = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(HERE)))), 'skills')
FLEET_GH = os.path.join(SKILLS, 'launch-fleet', 'scripts', 'fixtures', 'gh.py')
INSTALL_GH = os.path.join(SKILLS, 'install', 'tests', 'fixtures', 'fake_gh.py')
INIT_GH = os.path.join(os.path.dirname(HERE), 'init', 'fake_gh.py')


@functools.lru_cache(None)
def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_ISSUE_VIEW_SUB_ISSUES = '.subIssues.totalCount, (.subIssues.nodes[].number)'
_ISSUE_VIEW_BODY = '.body'
_ISSUE_VIEW_META = (
    '"#\\(.number)\\t\\([.blockedBy.nodes[].number] | sort | map("#" + tostring) '
    '| join(" ") | if . == "" then "none" else . end)\\t\\(.title)"'
)
_FAST_ISSUE_VIEW = {
    ('subIssues', '.subIssues'),
    ('number,title,blockedBy', '{number, title}'),
    ('subIssues', _ISSUE_VIEW_SUB_ISSUES),
    ('body', _ISSUE_VIEW_BODY),
    ('number,title,blockedBy', _ISSUE_VIEW_META),
}


def _fast_issue_view(argv):
    if not (len(argv) == 7 and argv[:2] == ['issue', 'view'] and argv[3] == '--json' and argv[5] == '--jq'):
        return None
    if not (argv[2].isascii() and argv[2].isdigit()):
        return None
    fields, expr = argv[4], argv[6]
    if (fields, expr) not in _FAST_ISSUE_VIEW:
        return None
    if os.environ.get('FAKE_GH_REVISION_WORLD') or os.environ.get('FAKE_GH_FAIL'):
        return None
    world_path = os.environ.get('FAKE_GH_WORLD') or ''
    logfile = os.environ.get('FAKE_GH_LOG') or ''
    if not world_path or not logfile:
        return None
    import json
    try:
        with open(world_path, encoding='utf-8') as handle:
            world = json.load(handle)
    except (OSError, ValueError):
        return None
    if not isinstance(world, dict):
        return None
    repo = world.get('repo')
    issues = world.get('issues')
    if not isinstance(repo, str) or not repo or not isinstance(issues, list):
        return None
    view_repo = os.environ.get('GH_REPO') or repo
    number = int(argv[2])

    def issue_repo(item):
        return (item.get('repo') or repo) if isinstance(item, dict) else repo

    def parent_repo(item):
        return (item.get('parentRepo') or issue_repo(item)) if isinstance(item, dict) else repo

    found = [item for item in issues
             if isinstance(item, dict) and type(item.get('number')) is int
             and item['number'] == number and issue_repo(item) == view_repo]
    if not found:
        return None
    issue = found[0]
    if fields == 'subIssues':
        subs = [s.get('number') for s in issues
                if isinstance(s, dict) and type(s.get('parent')) is int
                and s['parent'] == number and parent_repo(s) == view_repo]
        if not all(type(num) is int for num in subs):
            return None
        rendered = '\n'.join([str(len(subs)), *[str(num) for num in subs]]) + '\n'
        if expr == '.subIssues':
            data = {'totalCount': len(subs), 'nodes': [{'number': n} for n in subs]}
            rendered = json.dumps(data, ensure_ascii=False, indent=2) + '\n'
    elif expr == '{number, title}':
        data = {'number': number, 'title': issue.get('title')}
        rendered = json.dumps(data, ensure_ascii=False, indent=2).replace('\x7f', '\\u007f') + '\n'
    elif fields == 'body':
        body = issue.get('body')
        if body is None or body is False:
            body = ''
        if not isinstance(body, str):
            return None
        rendered = body + '\n'
    else:
        title = issue.get('title')
        raw_blocked = issue.get('blockedBy')
        blocked = [] if raw_blocked is None else raw_blocked
        if not isinstance(title, str) or not isinstance(blocked, list) or not all(type(b) is int for b in blocked):
            return None
        blockers = ' '.join('#%d' % b for b in sorted(blocked)) or 'none'
        rendered = '#%d\t%s\t%s\n' % (number, blockers, title)
    try:
        with open(logfile, 'a', encoding='utf-8') as log:
            log.write('issue view %s %s\n' % (argv[2], fields))
    except OSError:
        return None
    sys.stdout.write(rendered)
    return 0


def main(argv):
    fast = _fast_issue_view(argv)
    if fast is not None:
        return fast
    if (argv == ['api', 'user', '--jq', '.login']
            or argv[:2] == ['repo', 'view'] and len(argv) > 2 and not argv[2].startswith('-')
            or argv[:3] == ['api', '-X', 'POST'] and len(argv) > 3 and argv[3] == 'user/repos'
            or argv[:2] == ['api', 'graphql'] and any(arg.startswith('path=') for arg in argv[3::2])):
        return _load('_onboard_install_gh', INSTALL_GH).main(argv)
    if argv[:3] == ['api', '--include', '-X']:
        prev = os.environ.get('FAKE_GH_WORLD')
        os.environ['FAKE_GH_WORLD'] = os.environ['FAKE_GH_REPOS']
        try:
            mod = _load('_onboard_init_gh', INIT_GH)
            mod.WORLD = os.environ['FAKE_GH_WORLD']
            mod.INCLUDE = True
            return mod.main(argv)
        finally:
            if prev is None:
                os.environ.pop('FAKE_GH_WORLD', None)
            else:
                os.environ['FAKE_GH_WORLD'] = prev
    if argv[:2] == ['api', '--paginate'] and len(argv) == 5 and argv[3] == '--jq':
        import json
        import re
        import subprocess
        match = re.fullmatch(r'repos/([^/]+/[^/]+)/issues/([0-9]+)/comments\?per_page=100', argv[2])
        with open(os.environ['FAKE_GH_WORLD'], encoding='utf-8') as handle:
            world = json.load(handle)
        if not match or match[1] != world['repo'] or os.environ.get('FAKE_GH_COMMENTS_FAIL'):
            sys.stderr.write('synthetic: HTTP 404\n')
            return 1
        issue = [i for i in world['issues'] if i['number'] == int(match[2])]
        page = [{'body': c['body'], 'user': {'login': c.get('author', 'synthetic-factory[bot]')}
                 if c.get('author', 'synthetic-factory[bot]') is not None else None}
                for c in (issue[0]['comments'] if issue else [])]
        if argv[4] == '.[] | {author: .user.login, body} | @json':
            for item in page:
                value = {'author': (item['user'] or {}).get('login'), 'body': item['body']}
                print(json.dumps(value, ensure_ascii=False, separators=(',', ':')).replace('\x7f', '\\u007f'))
            return 0
        return subprocess.run(['jq', '-r', argv[4]], input=json.dumps(page), text=True).returncode
    return _load('_onboard_fleet_gh', FLEET_GH).run(argv)


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
