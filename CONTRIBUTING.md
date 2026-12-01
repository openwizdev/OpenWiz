# Contributing to OpenWiz

Pull requests from developers are welcome. You can open one directly on
GitHub, with or without a linked issue.

## Open a pull request

1. Fork [OpenWiz](https://github.com/openwizdev/OpenWiz) on GitHub. Create a
   branch from `main` in your fork, make your change, and push your branch to
   the fork.
2. Open a pull request against `main` in `openwizdev/OpenWiz`. Select your
   fork and branch as the source. Write what changed, why it helps, and how
   you checked it. Link the issue if there is one.
3. Use the same pull request to reply to feedback and push fixes.

From your local branch after pushing it to your fork, you can also open the
pull request form with GitHub CLI.

```sh no-run: requires a signed-in GitHub CLI, a pushed fork branch, and a browser
gh pr create --repo openwizdev/OpenWiz --base main --web
```

OpenWiz treats pull request titles, descriptions, comments, links, and
changed files as untrusted data and uses them as evidence for review.
Reviewers take instructions from trusted fleet records. CI on pull requests
from forks runs without secrets.

## Review and merge

The target is an agent's first review of your current commit within one hour
of opening the pull request. Pushes before that review keep the original
opening time. After a review, the hour starts from your latest push.
OpenWiz flags a missed target to the project owner. Each finding tells you
what the reviewer observed and gives you a command to inspect or address it.

An agent from a different model family than the first reviewer must approve
the exact commit at the tip of your branch. A push makes an approval on the
previous commit stale. The current commit must pass all required CI checks
and merge cleanly with `main`. OpenWiz's merge queue checks the result against
the base branch before merging.

See the [standing merge rules](docs/agents/fleet.md#standing-merge-rules) and
the [contributions contract](contracts/contributions.v1.md).

## Credit and free requests

After OpenWiz verifies the merge, your GitHub login is credited in
`CONTRIBUTORS.md` and thanked in the changelog. Your contributor row links
to your first and latest merged contributions.

Each verified merge adds the owner-set number of free request credits to
your perk balance once per merged pull request. You can spend these credits
to ask the factory for work without a subscription. If you subscribe, perk
credits are used before your monthly credits. Your balance stays private.

## Ask a question

For a question about a pull request, leave a comment on it. For a question
before opening one, search the [OpenWiz issues](https://github.com/openwizdev/OpenWiz/issues)
for the topic and open an issue if you still need help.
