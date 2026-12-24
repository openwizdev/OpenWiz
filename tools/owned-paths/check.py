#!/usr/bin/env python3
from datetime import datetime, timezone
import json
import os
import re
import subprocess
import sys

USAGE = """  check.py --pr N [--repo OWNER/NAME]           a pull request's changed files, as CI checks them
  check.py --ticket N [--base REF] [--repo ...] this branch's changes (committed and not) against REF"""

REPO_NAME = re.compile(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+')
LOGIN = re.compile(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})(?:\[bot\])?')
GRANT = re.compile(r'F4 supporting edits? granted', re.I)
PROTECTED_F4_LINE = re.compile(
    r'^[ ]{0,3}(?:\*\*F4 supporting edits? granted:\*\*|\*\*F4 supporting edits? granted\*\*:|'
    r'F4 supporting edits? granted:)\s*(.*?)\s*$', re.I)
PROTECTED_F4_BULLET = re.compile(r'^[ ]{0,3}[-*]\s+(.*?)\s*$')
PROTECTED_F4_NEGATION = re.compile(
    r'\b(?:exclud(?:e[sd]?|ing)|not|cannot|except|without|never|no|none|deny|denied|'
    r'refus(?:e[sd]?|ing)|revok(?:e[sd]?|ing)|withdraw(?:n|ing)?|rescind(?:ed|ing)?|'
    r'unapproved|disapproved|outside|unrelated|instead|rather|'
    r'omit(?:ted|ting)?|reject(?:ed|ing)?|skip(?:ped|ping)?|other\s+than)\b', re.I)
PROTECTED_F4_RESIDUAL = re.compile(r'[\s,;:.]*(?:and[\s,;:.]*)*', re.I)
PROTECTED_NONE_LINE = re.compile(r'^(?:-\s+)?`?none`?\.?$', re.I)
PROTECTED_BULLET_ANY = re.compile(r'^\s*(?:[-*+]|\d+\.)\s+')
STANDALONE_APPROVAL = re.compile(r'^\s*\*\*Approved on its own by\b', re.I)
OWNED_PATHS_LINE = re.compile(r'^\s*Owned paths:\s*(.+)$', re.I)
REPO_IN = re.compile(r'\bin\s+(`?)([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)\1(?=$|[\s,;.)])')
_REF = (r'(?:https://github\.com/([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)/issues/([1-9][0-9]*)\b'
        r'|(?<![A-Za-z0-9_.-])([A-Za-z0-9-]+/[A-Za-z0-9_.-]+)?#([1-9][0-9]*)\b)')
_REF_NC = (r'(?:https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+/issues/[1-9][0-9]*\b'
           r'|(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9-]+/[A-Za-z0-9_.-]+)?#[1-9][0-9]*\b)')
_LINK_KW = r'(Part of|Close[sd]?|Fix(?:e[sd])?|Resolve[sd]?|Refs)'
STANDALONE_LINK = re.compile(
    rf'^[ ]{{0,3}}(?:\*\*{_LINK_KW}:?\*\*|\*\*{_LINK_KW}\*\*:|{_LINK_KW}:?)\s+{_REF}(?:\s*\(([^()\n]*)\))?\.?[ \t]*$', re.I)
FENCE_OPEN = re.compile(r'^[ ]{0,3}(`{3,}|~{3,})(.*)$')
ATX_HEADING = re.compile(r'^[ ]{0,3}#{1,6}(?:[ \t]|$)')
SETEXT_UNDERLINE = re.compile(r'^[ ]{0,3}(?:=+|-+)[ \t]*$')
HTML_MARKUP = re.compile(r'<(?:[!?/]|[A-Za-z][A-Za-z0-9-]*(?:[\s/>]|$))')
HTML_BLOCK_OPEN = re.compile(
    r'^[ ]{0,3}<(details|div|table|blockquote|section|aside|figure|p|ul|ol|dl|pre|'
    r'header|footer|nav|article|main|center)(?:[\s][^<>]*)?(?<!/)>', re.I)
HTML_VOID_LINE = re.compile(r'^[ ]{0,3}<(?:br|hr|img)(?:[\s][^<>]*)?/?>[ \t]*$', re.I)
INLINE_CODE = re.compile(r'(?<!`)(`+)(?!`)(?:(?!\1).)*?(?<!`)\1(?!`)')
TICKET_REF = re.compile(_REF, re.I)
EMPHASIS = re.compile(rf'({_REF_NC})|(?<![\w/.-])_+(?=\S)|(?<=\S)_+(?![\w/#-])', re.I)
_REF_LIST = rf'((?:(?:ticket|issue)\s+)?{_REF_NC}(?:(?:\s*,\s*(?:(?:and|or|nor)\s+)?|\s+(?:and|or|nor)\s+)(?:(?:ticket|issue)\s+)?{_REF_NC})*)'
_NEG = r"\b(?:[A-Za-z]+n['’]t|not|cannot|never|no\s+longer|neither)\b\s+(?:(?:really|actually|directly|currently|meant\s+to|intended\s+to|supposed\s+to)\s+)?(?:be\s+)?"
DISAVOW_ANY = re.compile(
    rf'(?:{_NEG}(?:(?:a\s+)?part\s+of|link(?:ed|ing|s)?(?:\s+to)?|related\s+to|belong(?:s|ing)?\s+to|'
    rf'associated\s+with|tracked\s+(?:by|under|in)|tracking|scoped\s+to)|\bunrelated\s+to|\bexclud(?:e[sd]?|ing)):?\s+{_REF_LIST}', re.I)
DISAVOW_CLOSING = re.compile(rf'{_NEG}(?:close[sd]?|closing|fix(?:e[sd]|ing)?|resolve[sd]?|resolving):?\s+{_REF_LIST}', re.I)
NAMED_LINK = re.compile(rf'\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?|part\s+of)\b:?\s+{_REF}', re.I)
FLEET = 'docs/agents/fleet.md'
ITS_TESTS = re.compile(r',?\s+(?:and|plus)\s+its\s+tests'
                       r'(?:\s+in\s+`[A-Za-z0-9-]+/[A-Za-z0-9_.-]+`)?\s*(\(.*)?$', re.I)
TEST_NAME = re.compile(r'test_(.+)\.py|(.+)_test\.py|(.+)\.test\.(?:ts|tsx|mjs)|(.+)_tests?\.rs')
ISO_TIMESTAMP = re.compile(
    r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,6})\d*)?(Z|[+-]\d{2}:\d{2})$')

PR_QUERY = '''query($owner: String!, $name: String!, $number: Int!, $files: String, $comments: String) {
  repository(owner: $owner, name: $name) { pullRequest(number: $number) {
    body baseRefOid
    closingIssuesReferences(first: 50) { nodes { number repository { nameWithOwner } } }
    files(first: 100, after: $files) { pageInfo { hasNextPage endCursor } nodes { path } }
    comments(first: 100, after: $comments) { pageInfo { hasNextPage endCursor }
      nodes { id createdAt lastEditedAt author { __typename login } body
        reactions(first: 100, content: THUMBS_UP) { pageInfo { hasNextPage endCursor }
          nodes { content createdAt user { __typename login } } } } } } } }'''
ISSUE_QUERY = '''query($owner: String!, $name: String!, $number: Int!, $comments: String) {
  repository(owner: $owner, name: $name) { issueOrPullRequest(number: $number) {
    __typename ... on Issue { body comments(first: 100, after: $comments) {
      pageInfo { hasNextPage endCursor }
      nodes { id createdAt lastEditedAt author { __typename login } body
        reactions(first: 100, content: THUMBS_UP) { pageInfo { hasNextPage endCursor }
          nodes { content createdAt user { __typename login } } } } } } } } }'''
REACTIONS_QUERY = '''query($id: ID!, $after: String) {
  node(id: $id) { ... on IssueComment {
    reactions(first: 100, content: THUMBS_UP, after: $after) {
      pageInfo { hasNextPage endCursor }
      nodes { content createdAt user { __typename login } } } } } }'''
BLOB_QUERY = '''query($owner: String!, $name: String!, $expression: String!) {
  repository(owner: $owner, name: $name) { object(expression: $expression) { ... on Blob { text } } } }'''


class Unreadable(Exception):
    pass


def run(argv, what):
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        raise Unreadable(f'cannot read {what}')
    if r.returncode:
        raise Unreadable(f'cannot read {what}')
    return r.stdout


def graphql(query, what, root=False, **variables):
    argv = ['gh', 'api', 'graphql', '-f', f'query={query}']
    for k, v in variables.items():
        if v is not None:
            argv += ['-F' if isinstance(v, int) else '-f', f'{k}={v}']
    try:
        data = json.loads(run(argv, what))
        return data['data'] if root else data['data']['repository']
    except (ValueError, KeyError, TypeError):
        raise Unreadable(f'cannot read {what}: unexpected shape')


def section(text, heading):
    lines, inside = [], False
    for line in text.splitlines():
        if line.startswith('## '):
            inside = line[3:].strip().lower() == heading
            continue
        if inside:
            lines.append(line)
    return lines


def has_section(text, heading):
    return any(l.startswith('## ') and l[3:].strip().lower() == heading for l in text.splitlines())


def is_path(token):
    return (token and token.strip() == token and ' ' not in token and not token.startswith('/')
            and '..' not in token.split('/') and '<' not in token)


def its_tests(m):
    rest, depth = (m.group(1) or '') if m else '', 0
    for i, c in enumerate(rest):
        depth += (c == '(') - (c == ')')
        if depth == 0:
            return m if not rest[i + 1:].strip() else None
    return m if not rest else None


def owned_paths(body, repo):
    paths, unparsed = [], []
    for line in section(body, 'owned paths'):
        if not line.startswith('- '):
            continue
        text = line[2:].strip()
        tokens = list(re.finditer(r'`([^`]*)`', text))
        repos = {m.group(1).lower() for m in tokens
                 if REPO_NAME.fullmatch(m.group(1)) and text[:m.start()].endswith('in ')}
        found = []
        for m in tokens:
            token, tail = m.group(1), its_tests(ITS_TESTS.match(text, m.end()))
            inner = its_tests(ITS_TESTS.search(token))
            if inner:
                token, tail = token[:inner.start()], inner
            if token.lower() not in repos and is_path(token):
                found.append((token, bool(tail)))
        if len(repos) > 1:
            found = []
        if (next(iter(repos)) if repos else repo) != repo:
            continue
        paths += found
        if not found:
            unparsed.append(text)
    return paths, unparsed


def covers(rule, path):
    rule = rule[2:] if rule.startswith('./') else rule
    if any(c in rule for c in '*?['):
        pattern = ''
        for part in re.split(r'(\*\*/?|\*|\?)', rule.rstrip('/')):
            pattern += {'**/': '(?:.*/)?', '**': '.*', '*': '[^/]*', '?': '[^/]'}.get(part, re.escape(part))
        return re.fullmatch(pattern + r'(?:/.*)?', path) is not None
    rule = rule.rstrip('/')
    return path == rule or path.startswith(rule + '/')


def tests_of(rule, path):
    rule = rule[2:] if rule.startswith('./') else rule
    if any(c in rule for c in '*?['):
        return False
    folder, _, name = rule.rstrip('/').rpartition('/')
    stem, prefix = name.split('.')[0], folder + '/' if folder else ''
    if not path.startswith(prefix):
        return False
    rest = path[len(prefix):]
    if rest == f'{stem}/tests.rs':
        return True
    top, _, below = rest.partition('/')
    if top in ('tests', 'test') and below:
        return stem in naming(below)
    return not below and bool({stem, folder.rpartition('/')[2]} & naming(rest, marked=True))


def naming(path, marked=False):
    folders, _, name = path.rpartition('/')
    m = TEST_NAME.fullmatch(name)
    if marked and not m:
        return set()
    name = next(g for g in m.groups() if g) if m else name.rpartition('.')[0] or name
    return set(re.split(r'[_.\-/]', f'{folders}/{name}')) - {'', 'test', 'tests'}


def record_authors(fleet):
    rows = [l for l in section(fleet, 'github identity') if re.match(r'\|\s*Record authors\s*\|', l)]
    if len(rows) != 1:
        return set()
    cell = rows[0].split('|')[2].strip()
    names = [x.strip() for x in cell.split(',')] if cell else []
    names = [x[1:-1] if len(x) > 1 and x[0] == x[-1] == '`' else '' for x in names]
    return {x.lower() for x in names} if names and all(LOGIN.fullmatch(x) for x in names) else set()


def owner_login(fleet):
    humans = sorted(x for x in record_authors(fleet) if not x.endswith('[bot]'))
    return humans[0] if len(humans) == 1 else None


def bot_authors(fleet):
    return {x for x in record_authors(fleet) if x.endswith('[bot]')}


def is_trusted_bot(comment, bots):
    a = comment.get('author') or {}
    login = str(a.get('login') or '').lower()
    return a.get('__typename') == 'Bot' and bool(login) and (login + '[bot]') in bots


def exact_path(rule, path):
    rule = rule[2:] if rule.startswith('./') else rule
    return not any(c in rule for c in '*?[') and not rule.endswith('/') and rule == path


def protected_paths(fleet):
    headings = sum(1 for l in fleet.splitlines()
                   if l.startswith('## ') and l[3:].strip().lower() == 'protected paths')
    if headings == 0:
        return []
    if headings > 1:
        raise Unreadable(f'{FLEET} has duplicate ## Protected paths sections')
    sec_lines = section(fleet, 'protected paths')
    non_blank = [line for line in sec_lines if line.strip()]
    if any(PROTECTED_NONE_LINE.fullmatch(line.strip()) for line in non_blank):
        if len(non_blank) == 1 and not non_blank[0].startswith(('    ', '\t')):
            return []
        raise Unreadable(f'malformed protected path entry in {FLEET}')
    paths = []
    for line in sec_lines:
        if line.startswith('- '):
            tokens = re.findall(r'`([^`]*)`', line[2:])
            valid = [t for t in tokens if is_path(t)]
            if not valid or len(valid) != len(tokens):
                raise Unreadable(f'malformed protected path entry in {FLEET}')
            for p in valid:
                if p not in paths:
                    paths.append(p)
        elif PROTECTED_BULLET_ANY.match(line):
            raise Unreadable(f'malformed protected path entry in {FLEET}')
    if not paths:
        raise Unreadable(f'{FLEET} has an empty ## Protected paths section')
    return paths


def parse_timestamp(value):
    if not isinstance(value, str):
        return None
    m = ISO_TIMESTAMP.fullmatch(value)
    if not m:
        return None
    base, frac, tz = m.groups()
    frac_part = f'.{frac.ljust(6, "0")}' if frac else ''
    tz_part = '+00:00' if tz == 'Z' else tz
    try:
        dt = datetime.fromisoformat(f'{base}{frac_part}{tz_part}')
    except ValueError:
        return None
    return dt.astimezone(timezone.utc) if dt.tzinfo is not None else None


def has_owner_thumbs_up(comment, owner):
    if not owner or not isinstance(comment, dict):
        return False
    if 'lastEditedAt' not in comment or 'createdAt' not in comment:
        return False
    created_at = parse_timestamp(comment.get('createdAt'))
    if created_at is None:
        return False
    last_edited_raw = comment.get('lastEditedAt')
    last_edited = None if last_edited_raw is None else parse_timestamp(last_edited_raw)
    if last_edited_raw is not None and last_edited is None:
        return False
    reactions = comment.get('reactions')
    if not isinstance(reactions, dict):
        return False
    page_info = reactions.get('pageInfo')
    if not isinstance(page_info, dict) or page_info.get('hasNextPage') is not False:
        return False
    nodes = reactions.get('nodes')
    if not isinstance(nodes, list):
        return False
    for rx in nodes:
        if not isinstance(rx, dict) or rx.get('content') != 'THUMBS_UP':
            continue
        user = rx.get('user')
        if not isinstance(user, dict):
            continue
        typename = user.get('__typename')
        if typename is not None and typename != 'User':
            continue
        login = user.get('login')
        if not isinstance(login, str) or login.lower() != owner:
            continue
        rx_at = parse_timestamp(rx.get('createdAt'))
        if rx_at is None or rx_at < created_at:
            continue
        if last_edited is not None and last_edited >= rx_at:
            continue
        return True
    return False


def standing(fleet, tickets):
    out = []
    for line in section(fleet, 'supporting edits'):
        if re.match(r'\d+\. ', line):
            for token in re.findall(r'`([^`]*)`', line):
                for n in tickets:
                    p = token.replace('<ticket>', str(n))
                    if is_path(p) and p not in out:
                        out.append(p)
    return out


def author(comment):
    a = comment.get('author') or {}
    login = str(a.get('login') or '').lower()
    return {login, login + '[bot]'} if a.get('__typename') == 'Bot' else {login}


def _strip_parens(text):
    out, depth = [], 0
    for ch in text:
        if ch == '(':
            depth += 1
        elif ch == ')' and depth:
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return ''.join(out)


def _standalone_owned_paths(body, repo):
    if not STANDALONE_APPROVAL.match(body):
        return []
    owner = repo.split('/')[0]
    found = []
    for line in body.splitlines():
        m = OWNED_PATHS_LINE.match(line)
        if not m:
            continue
        text = _strip_parens(m.group(1))
        repos, repo_spans = set(), []
        for rm in REPO_IN.finditer(text):
            cand = rm.group(2)
            if cand.split('/')[0].lower() == owner or '.' not in cand.split('/')[1]:
                repos.add(cand.lower())
                if rm.group(1):
                    repo_spans.append((rm.start(2) - 1, rm.end(2) + 1))
        if len(repos) > 1 or (repos and repo not in repos):
            continue
        for t in re.finditer(r'`([^`]*)`', text):
            if any(start <= t.start() and t.end() <= end for start, end in repo_spans):
                continue
            token = t.group(1)
            if is_path(token) and not token.startswith('-'):
                found.append(token)
    return found


def _f4_grant_paths(body, repo):
    m = GRANT.search(body)
    if not m:
        return []
    text = body[m.end():]
    owner = repo.split('/')[0]
    repos, paths = set(), []
    for t in re.finditer(r'`([^`]*)`', text):
        token = t.group(1)
        if (REPO_NAME.fullmatch(token) and text[:t.start()].endswith('in ')
                and (token.split('/')[0].lower() == owner or '.' not in token.split('/')[1])):
            repos.add(token.lower())
        elif is_path(token):
            paths.append(token)
    return paths if (not repos or repo in repos) else []


def _parse_protected_f4_entry(text, owner, repos, paths):
    pos = 0
    before = len(paths)
    residual_parts = []
    for t in re.finditer(r'`([^`]*)`', text):
        prefix = text[pos:t.start()]
        token = t.group(1)
        in_repo = re.search(r'\bin\s+$', prefix, re.I)
        if (in_repo and REPO_NAME.fullmatch(token)
                and (token.split('/')[0].lower() == owner or '.' not in token.split('/')[1])):
            repos.add(token.lower())
            residual_parts.append(prefix[:in_repo.start()])
        elif is_path(token):
            paths.append(token)
            residual_parts.append(prefix)
        else:
            return False
        pos = t.end()
    residual_parts.append(text[pos:])
    residual = ''.join(residual_parts)
    if len(paths) == before or '`' in residual or PROTECTED_F4_NEGATION.search(residual):
        return False
    return PROTECTED_F4_RESIDUAL.fullmatch(residual) is not None


def _protected_f4_grant_paths(body, repo):
    if not body or len(GRANT.findall(body)) != 1:
        return []
    lines = body.splitlines()
    owner = repo.split('/')[0]
    in_fence = False
    decl_idx = None
    decl_rest = ''
    for idx, line in enumerate(lines):
        if re.match(r'^\s*(```|~~~)', line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = PROTECTED_F4_LINE.match(line)
        if m:
            decl_idx = idx
            decl_rest = m.group(1)
            break
    if decl_idx is None:
        return []
    decl_lines = {decl_idx}
    repos, paths = set(), []
    if decl_rest and not _parse_protected_f4_entry(decl_rest, owner, repos, paths):
        return []
    idx = decl_idx + 1
    while idx < len(lines):
        bm = PROTECTED_F4_BULLET.match(lines[idx])
        if not bm:
            break
        decl_lines.add(idx)
        if not _parse_protected_f4_entry(bm.group(1), owner, repos, paths):
            return []
        idx += 1
    if not paths or len(repos) > 1 or (repos and repo not in repos):
        return []
    for idx, line in enumerate(lines):
        if idx in decl_lines:
            if PROTECTED_F4_NEGATION.search(re.sub(r'`[^`]*`', '', line)):
                return []
            continue
        if not PROTECTED_F4_NEGATION.search(line):
            continue
        mentioned = [t.group(1) for t in re.finditer(r'`([^`]*)`', line) if is_path(t.group(1))]
        if not mentioned or any(covers(m, p) or covers(p, m) for p in paths for m in mentioned):
            return []
    return paths


def grant_paths(body, repo):
    return _f4_grant_paths(body, repo) + _standalone_owned_paths(body, repo)


def _scan_html_comments(line, in_comment, strict=True):
    pos, out, had = 0, [], in_comment
    while pos < len(line):
        if in_comment:
            close_at, nested_at = line.find('-->', pos), line.find('<!--', pos)
            if strict and nested_at != -1 and (close_at == -1 or nested_at < close_at):
                return None
            if close_at == -1:
                break
            in_comment, pos = False, close_at + 3
        else:
            open_at, stray_at = line.find('<!--', pos), line.find('-->', pos)
            if strict and stray_at != -1 and (open_at == -1 or stray_at < open_at):
                return None
            if open_at == -1:
                out.append(line[pos:])
                break
            out.append(line[pos:open_at])
            had, in_comment, pos = True, True, open_at + 4
    visible = ''.join(out)
    return None if (strict and had and visible.strip()) else (visible, had, in_comment)


def _fence_state(fence, line):
    if fence is not None:
        return None if re.match(r'^[ ]{0,3}' + re.escape(fence[0]) + r'{' + str(fence[1]) + r',}[ \t]*$', line) else fence
    fm = FENCE_OPEN.match(line)
    return (fm.group(1)[0], len(fm.group(1))) if (fm and not (fm.group(1)[0] == '`' and '`' in fm.group(2))) else None


def _scan_html_block_line(tag, depth, in_comment, fence, line, start=0):
    if fence is not None or (start == 0 and not in_comment):
        nxt = _fence_state(fence, line)
        if fence is not None or nxt is not None:
            return (tag, depth, in_comment, nxt)
    open_re, close_re, pos = re.compile(rf'<{tag}(?:[\s][^<>]*)?(?<!/)>', re.I), re.compile(rf'</{tag}[ \t]*>', re.I), start
    while pos < len(line):
        if in_comment:
            close_at = line.find('-->', pos)
            if close_at == -1:
                return (tag, depth, True, None)
            in_comment, pos = False, close_at + 3
        elif line.startswith('<!--', pos):
            in_comment, pos = True, pos + 4
        elif depth == 0:
            if not line[pos].isspace():
                return None
            pos += 1
        elif (om := open_re.match(line, pos)):
            depth, pos = depth + 1, om.end()
        elif (cm := close_re.match(line, pos)):
            depth, pos = depth - 1, cm.end()
        else:
            pos += 1
    return (None, 0, False, None) if (depth == 0 and not in_comment) else (tag, depth, in_comment, None)


def _preamble_linked_refs(repo, lines):
    fence, in_comment, html_block, records = None, False, None, []
    for idx, line in enumerate(lines):
        if fence is not None:
            fence = _fence_state(fence, line)
            continue
        if html_block is None and not in_comment and ATX_HEADING.match(line):
            break
        if html_block is None and not in_comment and HTML_VOID_LINE.match(line):
            records.append((idx, 'html_block', None))
            continue
        if html_block is not None or (not in_comment and (hm := HTML_BLOCK_OPEN.match(line))):
            args = (*html_block, line) if html_block is not None else (hm.group(1).lower(), 1, False, None, line, hm.end())
            if (html_block := _scan_html_block_line(*args)) is None:
                return [], set()
            if html_block[0] is None:
                html_block = None
                records.append((idx, 'html_block', None))
            continue
        if (scanned := _scan_html_comments(line, in_comment)) is None:
            return [], set()
        visible, had_comment, in_comment = scanned
        if had_comment:
            records.append((idx, 'comment', None))
        elif (fence := _fence_state(None, visible)) is not None:
            records.append((idx, 'other', None))
        elif HTML_MARKUP.search(visible):
            return [], set()
        elif SETEXT_UNDERLINE.match(visible):
            if records and records[-1][1] in ('link', 'part_of', 'closing', 'other'):
                records.pop()
                break
            records.append((idx, 'other', None))
        elif not visible.strip():
            records.append((idx, 'blank', None))
        elif (m := STANDALONE_LINK.match(visible)):
            kw = (m.group(1) or m.group(2) or m.group(3)).lower()
            kind = 'part_of' if kw == 'part of' else ('link' if kw == 'refs' else 'closing')
            note = _strip_emphasis(m.group(8) or '')
            if note and (kind != 'part_of' or TICKET_REF.search(note) or PROTECTED_F4_NEGATION.search(note)):
                records.append((idx, 'other', None))
            else:
                ref = None if kind == 'link' else (m.group(4) or m.group(6) or repo, int(m.group(5) or m.group(7)))
                records.append((idx, kind, ref))
        else:
            records.append((idx, 'other', None))
    if fence is not None or in_comment or html_block is not None:
        return [], set()
    allowed = {'blank', 'comment', 'html_block', 'link', 'part_of', 'closing'}
    found_refs, decl_lines = [], set()
    for pos, (idx, kind, ref) in enumerate(records):
        if kind in ('part_of', 'closing') and (pos == 0 or records[pos - 1][1] in allowed) and (
                pos + 1 == len(records) or records[pos + 1][1] in allowed):
            found_refs.append((kind, ref[0], ref[1]))
            decl_lines.add(idx)
    return found_refs, decl_lines


def _strip_emphasis(text):
    return EMPHASIS.sub(lambda m: m.group(1) or '', text.replace('*', ''))


def _body_mentions(repo, lines, decl_lines):
    disavow_any, disavow_closing, named, fence, in_comment, para = set(), set(), [], None, False, []

    def flush(extra=None):
        chunk = _strip_emphasis(INLINE_CODE.sub(' ', ' '.join(para) if extra is None else extra))
        if extra is None:
            para.clear()
        for pat, dst in ((DISAVOW_ANY, disavow_any), (DISAVOW_CLOSING, disavow_closing)):
            for m in pat.finditer(chunk):
                for rm in TICKET_REF.finditer(m.group(1)):
                    dst.add(((rm.group(1) or rm.group(3) or repo).lower(), int(rm.group(2) or rm.group(4))))
        rest = DISAVOW_CLOSING.sub(' ; ', DISAVOW_ANY.sub(' ; ', chunk))
        named.extend((m.group(1) or m.group(3) or repo, int(m.group(2) or m.group(4))) for m in NAMED_LINK.finditer(rest))

    for idx, line in enumerate(lines):
        if fence is not None:
            fence = _fence_state(fence, line)
            continue
        if idx in decl_lines:
            flush()
            continue
        visible, _, in_comment = _scan_html_comments(line, in_comment, strict=False)
        if (fence := _fence_state(None, visible)) is not None or not line.strip() or re.match(r'^[ ]{0,3}>', visible) or (
                not para and visible.startswith(('    ', '\t'))):
            flush()
        elif ATX_HEADING.match(visible):
            flush()
            flush(re.sub(r'^[ ]{0,3}#{1,6}[ \t]*', '', visible).strip())
        elif visible.strip():
            para.append(visible.strip())
    flush()
    return disavow_any, disavow_closing, named


def linked(repo, body, closing):
    return _links(repo, body, closing)[:2]


def _links(repo, body, closing):
    target, mine, other_map, refs = repo.lower(), [], {}, []
    for node in (closing if isinstance(closing, (list, tuple)) else ()):
        if isinstance(node, dict) and type(node.get('number')) is int and node['number'] > 0:
            nwo = node['repository'].get('nameWithOwner') if isinstance(node.get('repository'), dict) else None
            if isinstance(nwo, str) and REPO_NAME.fullmatch(nwo):
                refs.append((nwo, node['number']))
    lines = (body if isinstance(body, str) else '').replace('\r\n', '\n').replace('\r', '\n').split('\n')
    body_refs, decl_lines = _preamble_linked_refs(repo, lines)
    disavow_any, disavow_closing, named = _body_mentions(repo, lines, decl_lines)
    refs += [(r, n) for kind, r, n in body_refs
             if (r.lower(), n) not in disavow_any and (kind != 'closing' or (r.lower(), n) not in disavow_closing)]
    for r, n in refs:
        if r.lower() == target:
            if n not in mine:
                mine.append(n)
        else:
            other_map.setdefault((r.lower(), n), (r, n))
    uncounted = {n for r, n in [ref[1:] for ref in body_refs] + named if r.lower() == target} - set(mine)
    return mine, [other_map[k] for k in sorted(other_map)], sorted(uncounted)


def owns_paths(ticket):
    return ticket is not None and has_section(ticket['body'], 'owned paths')


def judge(repo, files, tickets, other_refs, fleet, pr_comments, pr_label, shown):
    for r, n in other_refs:
        print(f'owned-paths: note: {r}#{n} is not a ticket in {shown}: not checked here')
    if not tickets:
        print(f'owned-paths: note: {pr_label} links no ticket in {shown}: nothing to check')
        return 0
    for n, t in tickets.items():
        if not has_section(t['body'], 'owned paths'):
            print(f'owned-paths: note: #{n} has no ## Owned paths section: nothing to check')
    tickets = {n: t for n, t in tickets.items() if owns_paths(t)}
    if not tickets:
        return 0
    owned, unparsed = [], []
    for t in tickets.values():
        p, u = owned_paths(t['body'], repo)
        owned += p
        unparsed += u
    trusted = record_authors(fleet)
    if not trusted:
        print(f'owned-paths: note: no record authors in {FLEET} at the base: no grant is trusted')
    protected = protected_paths(fleet)
    owner = owner_login(fleet)
    bots = bot_authors(fleet)
    if protected and not owner:
        print(f'owned-paths: note: no single owner login in {FLEET} at the base: no protected grant is trusted')
    owned_by = {}
    needed_protected = set()
    for path in files:
        by = (next((f'by `{r}`' for r, _ in owned if covers(r, path)), None)
              or next((f'tests of `{r}`' for r, t in owned if t and tests_of(r, path)), None))
        if by:
            owned_by[path] = by
        elif any(covers(p, path) for p in protected):
            needed_protected.add(path)
    granted, protected_granted = [], []
    comment_sources = [(f'ticket #{n}', c) for n, t in tickets.items() for c in t['comments']]
    comment_sources += [(pr_label, c) for c in pr_comments]
    for source_label, c in comment_sources:
        body = c.get('body') or ''
        if author(c) & trusted:
            granted += grant_paths(body, repo)
        if needed_protected and is_trusted_bot(c, bots):
            matching = [r for r in _protected_f4_grant_paths(body, repo)
                        if any(exact_path(r, p) for p in needed_protected)]
            if matching:
                complete_comment_reactions(c, source_label)
                if has_owner_thumbs_up(c, owner):
                    protected_granted += matching
    rule = standing(fleet, tickets)
    names = ', '.join(f'#{n}' for n in tickets)
    outside = 0
    for path in files:
        if path in owned_by:
            kind, by = 'owned', owned_by[path]
        elif path in needed_protected:
            hit = next((r for r in protected_granted if exact_path(r, path)), None)
            kind, by = ('granted', f'by `{hit}`') if hit else (None, None)
        else:
            kind, by = next(
                ((k, f'by `{r}`') for k, rules in (('standing', rule), ('granted', granted))
                 for r in rules if covers(r, path)),
                (None, None))
        if kind:
            print(f'{kind}: {path} ({by})')
        else:
            print(f'OUT: {path} (ticket {names})')
            if path in needed_protected and any(covers(r, path) for r in granted):
                print(f'owned-paths: note: {path} is a protected path: a grant comment counts only with '
                      f"the trusted bot's exact grant comment, the owner's live thumbs-up reaction and no later edit")
            outside += 1
    if outside:
        for text in unparsed:
            print(f'owned-paths: note: this owned bullet names no path to check: {text}')
        print(f'owned-paths: {outside} file(s) outside the owned paths and grants of ticket {names}: '
              f'move them out, or ask on the ticket for an F4 supporting edit grant naming each path')
        return 1
    print(f'owned-paths: ok: {len(files)} file(s) inside the owned paths and grants of ticket {names}')
    return 0


def complete_comment_reactions(c, what):
    if not isinstance(c, dict):
        return
    rx = c.get('reactions')
    if not isinstance(rx, dict):
        return
    page_info = rx.get('pageInfo')
    if not isinstance(page_info, dict) or not page_info.get('hasNextPage'):
        return
    cid = c.get('id')
    if not isinstance(cid, str) or not cid:
        raise Unreadable(f'cannot read reactions on {what}: missing comment id')
    nodes = list(rx.get('nodes') or [])
    after = page_info.get('endCursor')
    while True:
        if not after:
            raise Unreadable(f'cannot read reactions on {what}: missing cursor')
        data = graphql(REACTIONS_QUERY, f'reactions on {what}', root=True, id=cid, after=after)
        conn = ((data or {}).get('node') or {}).get('reactions')
        if (not isinstance(conn, dict) or not isinstance(conn.get('nodes'), list)
                or not isinstance(conn.get('pageInfo'), dict)):
            raise Unreadable(f'cannot read reactions on {what}: unexpected shape')
        nodes += conn['nodes']
        if not conn['pageInfo'].get('hasNextPage'):
            c['reactions'] = {'pageInfo': {'hasNextPage': False, 'endCursor': conn['pageInfo'].get('endCursor')},
                              'nodes': nodes}
            break
        after = conn['pageInfo'].get('endCursor')


def read_pr(repo, n):
    owner, name = repo.split('/')
    files, comments, cursors, done = [], [], {'files': None, 'comments': None}, set()
    while True:
        try:
            pr = graphql(PR_QUERY, f'pull request #{n}', owner=owner, name=name, number=n, **cursors)['pullRequest']
            base, body, closing = pr['baseRefOid'], pr['body'], pr['closingIssuesReferences']['nodes']
            for key, into, value in (('files', files, lambda x: x['path']), ('comments', comments, lambda x: x)):
                if key in done:
                    continue
                conn = pr[key]
                into += [value(x) for x in conn['nodes']]
                if conn['pageInfo']['hasNextPage']:
                    cursors[key] = conn['pageInfo']['endCursor']
                else:
                    done.add(key)
        except (KeyError, TypeError):
            raise Unreadable(f'cannot read pull request #{n}: unexpected shape')
        if len(done) == 2:
            return body or '', closing, files, comments, base


def read_ticket(repo, n):
    owner, name = repo.split('/')
    comments, after = [], None
    while True:
        node = graphql(ISSUE_QUERY, f'ticket #{n}', owner=owner, name=name, number=n, comments=after)
        node = (node or {}).get('issueOrPullRequest')
        if not isinstance(node, dict) or node.get('__typename') != 'Issue':
            return None
        try:
            comments += node['comments']['nodes']
            if not node['comments']['pageInfo']['hasNextPage']:
                return {'body': node['body'] or '', 'comments': comments}
            after = node['comments']['pageInfo']['endCursor']
        except (KeyError, TypeError):
            raise Unreadable(f'cannot read ticket #{n}: unexpected shape')


def read_fleet_remote(repo, base):
    owner, name = repo.split('/')
    node = graphql(BLOB_QUERY, f'{FLEET} at the base', owner=owner, name=name, expression=f'{base}:{FLEET}')
    text = ((node or {}).get('object') or {}).get('text')
    return text if isinstance(text, str) else ''


def changed(base):
    run(['git', 'rev-parse', '--verify', '--quiet', base + '^{commit}'], f'base {base}')
    paths = set()
    fields = run(['git', 'diff', '--name-status', '-z', '--find-renames', f'{base}...HEAD'], 'the diff').split('\0')
    i = 0
    while i < len(fields) and fields[i]:
        count = 2 if fields[i][:1] in ('R', 'C') else 1
        paths.update(fields[i + 1:i + 1 + count])
        i += 1 + count
    fields = run(['git', 'status', '--porcelain=v1', '-z', '--untracked-files=all'], 'git status').split('\0')
    i = 0
    while i < len(fields) and fields[i]:
        paths.add(fields[i][3:])
        if fields[i][:1] in ('R', 'C') or fields[i][1:2] in ('R', 'C'):
            i += 1
            paths.add(fields[i])
        i += 1
    return sorted(p for p in paths if p)


def main(argv):
    flags, i = {}, 0
    while i < len(argv):
        if argv[i] in ('--pr', '--ticket', '--repo', '--base') and i + 1 < len(argv) and argv[i] not in flags:
            flags[argv[i]], i = argv[i + 1], i + 2
        else:
            print(USAGE, file=sys.stderr)
            return 2
    shown = flags.get('--repo') or os.environ.get('GITHUB_REPOSITORY') or 'openwizdev/OpenWiz'
    repo = shown.lower()
    try:
        if not REPO_NAME.fullmatch(repo) or ('--pr' in flags) == ('--ticket' in flags):
            raise Unreadable('give exactly one of --pr N or --ticket N, and --repo OWNER/NAME')
        if '--pr' in flags:
            n = int(flags['--pr'])
            body, closing, files, pr_comments, base = read_pr(repo, n)
            numbers, other, uncounted = _links(repo, body, closing)
            fleet = read_fleet_remote(repo, base)
            label = f'pull request #{n}'
        else:
            numbers, other, uncounted, pr_comments = [int(flags['--ticket'])], [], [], []
            base = flags.get('--base', 'origin/main')
            files = changed(base)
            try:
                fleet = run(['git', 'show', f'{base}:{FLEET}'], f'{FLEET} at {base}')
            except Unreadable:
                fleet = ''
            label = 'this branch'
        tickets = {}
        for t in numbers:
            node = read_ticket(repo, t)
            if node is None:
                print(f'owned-paths: note: #{t} is not an issue: not checked')
            else:
                tickets[t] = node
        if not any(map(owns_paths, tickets.values())):
            lost = [t for t in uncounted if owns_paths(read_ticket(repo, t))]
            for t in lost:
                print(f'owned-paths: {label} names ticket #{t}, but this check cannot count its link to #{t}: '
                      f'write `Part of #{t}` alone on its own line above the first heading, keep raw HTML out '
                      f'of that part and remove any text that denies the link')
            if lost:
                return 1
        return judge(repo, sorted(set(files)), tickets, other, fleet, pr_comments, label, shown)
    except ValueError:
        print('owned-paths: --pr and --ticket take a number', file=sys.stderr)
        return 2
    except Unreadable as e:
        print(f'owned-paths: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
