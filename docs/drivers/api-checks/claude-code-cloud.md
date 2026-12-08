# Claude Code cloud API check

openwiz:api-check v1

result: later: Anthropic does not document a programmable stop for an individual Claude Code cloud session.

start: `claude --cloud "<ticket-task>"` creates a new cloud session from the current repository and branch. The cloud guide does not specify a machine-readable start reply. The session ID is visible at claude.ai/code and exposed inside the cloud session as `CLAUDE_CODE_REMOTE_SESSION_ID` — https://code.claude.com/docs/en/claude-code-on-the-web#start-a-cloud-session-from-your-terminal (read 2026-11-28), https://code.claude.com/docs/en/env-vars (read 2026-11-28)

wake: `claude -p "<follow-up>" --cloud <session-id> --output-format json` queues a message in the existing cloud session. The CLI accepts a bare session ID or its claude.ai/code URL. Successful delivery reports `ok`, `session_id` and `url`. The send can exit before the turn runs — https://code.claude.com/docs/en/claude-code-on-the-web#send-follow-ups-from-the-cli (read 2026-11-28)

stop: Unresolved. The cloud guide documents browser archive and deletion and automatic environment expiry. Neither it nor the CLI reference documents a callable stop by session ID that ends only that cloud run and reclaims its resources — https://code.claude.com/docs/en/claude-code-on-the-web#work-with-sessions (read 2026-11-28), https://code.claude.com/docs/en/cli-reference (read 2026-11-28)

running: Unresolved for automation. The browser or app shows session progress. The follow-up JSON reports message delivery and has no running, idle or finished turn field. The CLI reference gives no cloud turn status command — https://code.claude.com/docs/en/claude-code-on-the-web#start-a-cloud-session-from-your-terminal (read 2026-11-28), https://code.claude.com/docs/en/claude-code-on-the-web#send-follow-ups-from-the-cli (read 2026-11-28), https://code.claude.com/docs/en/cli-reference (read 2026-11-28)

cost: Starting a session provisions an environment. Agent work on the initial task or a follow-up draws on the plan's shared usage limits. Anthropic charges no separate fee for its cloud VM and reclaims it after inactivity. The documented lifecycle has no programmable stop to end usage on demand — https://code.claude.com/docs/en/claude-code-on-the-web (read 2026-11-28), https://code.claude.com/docs/en/claude-code-on-the-web#environment-expired (read 2026-11-28)

login: `claude auth login` signs the vendor CLI in with the user's claude.ai account (N2). Cloud sessions require eligible plan access and the organization must enable `allow_remote_sessions`. A Console sign-in or API key alone does not grant this cloud session access — https://code.claude.com/docs/en/claude-code-on-the-web#unable-to-get-organization-uuid (read 2026-11-28), https://code.claude.com/docs/en/claude-code-on-the-web#send-follow-ups-from-the-cli (read 2026-11-28)
