#!/bin/sh
set -eu
case "$#:${1:-}" in
  0:|1:--fixtures-only) ;;
  *) echo "usage: sh .githooks/test.sh [--fixtures-only]" >&2; exit 2 ;;
esac

root="$(cd "$(dirname "$0")/.." && pwd -P)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
export GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL="$tmp/gitconfig"
git config --global user.name synthetic
git config --global user.email synthetic@users.noreply.github.com

fail() {
  echo "FAIL: $*" >&2
  exit 1
}

work="$tmp/work"
remote="$tmp/remote.git"
git init -q -b main "$work"
git init -q --bare "$remote"
git -C "$work" commit --allow-empty -qm 'Synthetic root'
public_root="$(git -C "$work" rev-parse HEAD)"
git -C "$work" commit --allow-empty -qm 'Synthetic anchor'
base="$(git -C "$work" rev-parse HEAD)"
git -C "$remote" fetch -q "$work" 'HEAD:refs/heads/topic' 'HEAD:refs/heads/keep'

mkdir -p "$tmp/.githooks" "$tmp/tools/privacy-check"
cp "${PRE_PUSH_HOOK:-$root/.githooks/pre-push}" "$tmp/.githooks/pre-push"
chmod +x "$tmp/.githooks/pre-push"
if [ -e "${COMMIT_MSG_HOOK:-$root/.githooks/commit-msg}" ]; then
  cp "${COMMIT_MSG_HOOK:-$root/.githooks/commit-msg}" "$tmp/.githooks/commit-msg"
  chmod +x "$tmp/.githooks/commit-msg"
fi
cp "$root"/tools/privacy-check/*.py "$tmp/tools/privacy-check/"
sed -e "s/^PUBLIC_ROOT = .*/PUBLIC_ROOT = '$public_root'/" \
    -e "s/^PUBLIC_ANCHOR = .*/PUBLIC_ANCHOR = '$base'/" \
    "$root/tools/privacy-check/check.py" > "$tmp/tools/privacy-check/check.py"
git -C "$work" config core.hooksPath "$tmp/.githooks"

cat > "$tmp/fixture-ssh" <<'SSH'
#!/bin/sh
exec git receive-pack "$FIXTURE_REMOTE"
SSH
chmod +x "$tmp/fixture-ssh"
unset GIT_SSH_COMMAND
export FIXTURE_REMOTE="$remote" GIT_SSH="$tmp/fixture-ssh" GIT_SSH_VARIANT=simple
git -C "$work" remote add fixture 'ssh://synthetic.invalid/fixture.git'
export OPENWIZ_PRIVACY_LITERALS="$tmp/literals"
literal='synthetic confidential sample for hook proof'
printf '%s\n' "$literal" > "$OPENWIZ_PRIVACY_LITERALS"

mkdir -p "$work/docs"
printf '%s\n' 'Synthetic clean change' > "$work/docs/change.txt"
git -C "$work" add docs/change.txt
git -C "$work" commit -qm 'Clean docs change'
clean="$(git -C "$work" rev-parse HEAD)"
git -C "$work" push fixture HEAD:refs/heads/topic ||
  fail 'a clean ref update must succeed without build dependencies'
[ "$(git -C "$remote" rev-parse refs/heads/topic)" = "$clean" ] ||
  fail 'the clean push did not update topic'
echo 'ok: clean ref update without build dependencies'

printf '%s\n' "$literal" > "$work/planted.txt"
git -C "$work" add planted.txt
git -C "$work" commit -qm 'Plant a synthetic private literal'
if git -C "$work" push fixture "$clean:refs/heads/keep" HEAD:refs/heads/topic > "$tmp/refusal" 2>&1; then
  fail 'a private literal must stop the whole push'
fi
grep -q '^T3 ' "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'expected a private literal finding'; }
[ "$(git -C "$remote" rev-parse refs/heads/keep)" = "$base" ] ||
  fail 'the refused push changed keep'
[ "$(git -C "$remote" rev-parse refs/heads/topic)" = "$clean" ] ||
  fail 'the refused push changed topic'
echo 'ok: a private literal stops both ref updates'

OPENWIZ_PRIVACY_LITERALS="$tmp/missing" git -C "$work" push fixture :refs/heads/topic ||
  fail 'deleting a ref must succeed without scanning'
status=0
git -C "$remote" show-ref --verify --quiet refs/heads/topic || status=$?
[ "$status" -eq 1 ] || fail 'the remote topic ref was not deleted'
[ "$(git -C "$remote" rev-parse refs/heads/keep)" = "$base" ] ||
  fail 'the deletion changed keep'
echo 'ok: deletion removes only the named ref'

git -C "$work" reset --hard -q "$clean"
personal_email='robin''@''mail.invalid'
GIT_AUTHOR_EMAIL="$personal_email" git -C "$work" commit --allow-empty -qm 'Personal author email'
if git -C "$work" push fixture HEAD:refs/heads/keep > "$tmp/refusal" 2>&1; then
  fail 'a personal author email must stop the push'
fi
grep -q '^C3 commit-1-author:1$' "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'expected C3 author refusal'; }
! grep -Fq "$personal_email" "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'refusal leaked author email'; }

git -C "$work" reset --hard -q "$clean"
GIT_COMMITTER_EMAIL="$personal_email" git -C "$work" commit --allow-empty -qm 'Personal committer email'
if git -C "$work" push fixture HEAD:refs/heads/keep > "$tmp/refusal" 2>&1; then
  fail 'a personal committer email must stop the push'
fi
grep -q '^C3 commit-1-committer:1$' "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'expected C3 committer refusal'; }
! grep -Fq "$personal_email" "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'refusal leaked committer email'; }

git -C "$work" reset --hard -q "$clean"
GIT_AUTHOR_EMAIL='41898282+synthetic-bot[bot]@users.noreply.github.com' \
  GIT_COMMITTER_EMAIL='noreply@github.com' \
  git -C "$work" commit --allow-empty -qm 'Bot author with GitHub web-flow committer'
git -C "$work" push fixture HEAD:refs/heads/keep ||
  fail 'bot author with GitHub web-flow committer must pass'
echo 'ok: commit email checks enforce noreply, bot and web-flow committer rules'

git -C "$work" reset --hard -q "$clean"
vendor_email='noreply''@''vendor.invalid'
if git -C "$work" commit --allow-empty -m '#5669: synthetic change' \
    -m "Co-Authored-By: Synthetic Model <$vendor_email>" > "$tmp/refusal" 2>&1; then
  fail 'a vendor Co-Authored-By email must stop the commit'
fi
grep -q '^T3 ' "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'expected T3 refusal on vendor Co-Authored-By email'; }
! grep -Fq "$vendor_email" "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'commit-msg refusal leaked vendor email'; }
[ "$(git -C "$work" rev-parse HEAD)" = "$clean" ] ||
  fail 'refused vendor Co-Authored-By commit still moved HEAD'

if git -C "$work" commit --allow-empty -m "Synthetic note with $literal" > "$tmp/refusal" 2>&1; then
  fail 'a private literal in commit message must stop the commit'
fi
grep -q '^T3 ' "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'expected T3 refusal on private literal in commit message'; }
! grep -Fq "$literal" "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'commit-msg refusal leaked private literal'; }
[ "$(git -C "$work" rev-parse HEAD)" = "$clean" ] ||
  fail 'refused private-literal commit still moved HEAD'

if OPENWIZ_PRIVACY_LITERALS="$tmp/missing" git -C "$work" commit --allow-empty -m 'Clean subject with missing literals' > "$tmp/refusal" 2>&1; then
  fail 'an unreadable OPENWIZ_PRIVACY_LITERALS file must fail commit-msg closed'
fi
[ "$(git -C "$work" rev-parse HEAD)" = "$clean" ] ||
  fail 'refused missing-literals commit still moved HEAD'

cat > "$tmp/clean-msg" <<'MSG'
#5669: clean synthetic subject

Built-by: synthetic-model
Co-Authored-By: Synthetic <synthetic@users.noreply.github.com>

# Please enter the commit message for your changes.
# On branch main
MSG
git -C "$work" commit --allow-empty -q -F "$tmp/clean-msg" ||
  fail 'a clean commit message with Built-by and noreply trailer must pass'
[ "$(git -C "$work" rev-parse HEAD)" != "$clean" ] ||
  fail 'clean commit did not advance HEAD'

private_work="$tmp/private-work"
git init -q -b main "$private_work"
git -C "$private_work" config core.hooksPath "$tmp/.githooks"
git -C "$private_work" remote add origin 'https://github.com/jparker2006/ClosedWiz.git'
git -C "$private_work" commit --allow-empty -q -m "Private repo commit with $literal and $vendor_email" ||
  fail 'commit-msg must skip private ClosedWiz origin'

spoof_work="$tmp/spoof-work"
git init -q -b main "$spoof_work"
git -C "$spoof_work" config core.hooksPath "$tmp/.githooks"
git -C "$spoof_work" remote add origin 'https://synthetic.invalid/user@github.com/jparker2006/ClosedWiz.git'
if git -C "$spoof_work" commit --allow-empty -m "Spoofed origin <$vendor_email>" > "$tmp/refusal" 2>&1; then
  fail 'a spoofed origin URL must not bypass commit-msg'
fi
grep -q '^T3 ' "$tmp/refusal" || { cat "$tmp/refusal" >&2; fail 'expected T3 refusal on spoofed origin'; }
echo 'ok: commit-msg blocks vendor Co-Authored-By emails and private literals while preserving ClosedWiz bypass'

python3 -I - "$root/.claude/settings.json" <<'PY'
import json, pathlib, sys
path = pathlib.Path(sys.argv[1])
if not path.is_file():
    sys.exit('missing .claude/settings.json')
data = json.loads(path.read_text(encoding='utf-8'))
attr = data.get('attribution')
if not isinstance(attr, dict) or attr.get('commit') != '' or attr.get('pr') != '':
    sys.exit(f'unexpected attribution config: {attr!r}')
PY
echo 'ok: .claude/settings.json disables automatic commit and PR attribution'
