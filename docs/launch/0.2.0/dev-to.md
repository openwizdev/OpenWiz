+++
channel = "dev-to"
scheduled_pt = "2026-12-08 10:30"
title = "From a ticket to a merged pull request with an agent fleet"
links = ["https://github.com/openwizdev/OpenWiz"]
media = []
status = "draft"
posted_link = ""
claims = []
review_notes = """
The time is a placeholder for the launch-day runbook. Use DEV's AI-assisted article guidelines at https://dev.to/guidelines-for-ai-assisted-articles-on-dev/. Keep the teaching focus and AI disclosure. The owner checks the walkthrough for accuracy and replies in their own words. The article describes the documented workflow without promising new 0.2.0 capabilities or a timed result.
"""
+++

When one coding agent opens a pull request, you can follow the work in its chat. When several agents work in parallel, chat history gets harder to use. Which agent is building the ticket? Which commit did the reviewer see? Which change actually landed?

OpenWiz is an open-source kernel for coordinating coding agents in fleets. A fleet takes an agreed plan and runs its tickets through build, review and merge. GitHub is where you can follow the handoffs. Here's how I would follow a small ticket from the initial prompt to the merged change.

## The first ten minutes

### Minutes 0–2 — Check your tools

Open a coding agent you already use. In a terminal, check for Git, the GitHub CLI and Python. The installer expects Python 3.9 or newer.

```sh
git --version &&
gh --version &&
python3 --version
```

Give your agent the prompt `Install OpenWiz from github.com/openwizdev/OpenWiz`. The [project repository](https://github.com/openwizdev/OpenWiz) documents the installer. Follow the installer prompts. Choose where your agents should run and complete any requested account sign-in yourself.

### Minutes 2–5 — Agree on one small outcome

When onboarding offers a first fleet, choose the demo repository if you want a clean starting point. Give the agent one task you can verify by looking at the result. For example, ask for a task list that shows an empty-state message until the first task is added. Agree on the expected behavior before starting the fleet.

The scope is small enough to answer a concrete question during review. If the list starts empty, does the message appear and then disappear when the first task is added?

### Minutes 5–10 — Follow the ticket

Confirm the first fleet's scope and approve the start on the host you selected. Open the spec in GitHub and follow its ticket to the pull request when it appears. Use these ten minutes as a guide to getting oriented. Sign-in, build and CI time vary.

## Follow the handoffs

1. **Plan.** The spec records the goal. The ticket names the files the builder can change, its dependencies and the evidence it owes. A ticket waits while work it depends on is still open.
2. **Build.** The builder works on a ticket branch, checks the expected behavior and opens a pull request. For the empty-state example, the useful evidence is a check that covers the empty list and the transition after the first task is added.
3. **Review.** A reviewer checks the pull request against the ticket at a specific commit. If the builder makes a correction, follow the new commit and its checks.
4. **Merge.** The project applies its merge rules. GitHub's recorded merge is the result to look for when you want to know if the change landed.

Once the pull request exists, paste its GitHub URL at the terminal prompt below. The command reads the pull request using your existing GitHub CLI session.

```sh no-run: needs an existing pull request and a GitHub session with access to it
printf 'Pull request URL: '
IFS= read -r pr_url &&
gh pr view --json state,headRefOid,statusCheckRollup,mergedAt -- "$pr_url"
```

Compare `headRefOid` with the commit the review names. Look at `statusCheckRollup` for check results at that head. After the merge, `state` is `MERGED` and `mergedAt` records when it happened. Those fields let you follow the ticket even if you never saw the builder's chat.

This article was drafted with AI assistance.
