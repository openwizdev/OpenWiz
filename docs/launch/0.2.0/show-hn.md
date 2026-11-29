+++
channel = "show-hn"
scheduled_pt = "2026-12-08 08:00"
title = "Show HN: [owner to write title]"
links = ["https://github.com/openwizdev/OpenWiz"]
media = []
status = "draft"
posted_link = ""
claims = []
review_notes = """
Owner handoff. Write the actual title, first comment and all replies from scratch. Hacker News requires human-written posts and comments. Use the repository as the submission URL once you have confirmed a reader can try the shipped build. Stay for the discussion and let readers respond on their own. Rules read 2026-11-28: https://news.ycombinator.com/showhn.html and https://news.ycombinator.com/newsguidelines.html.
The date is a runbook placeholder. Before approving, record any 0.2.0 claim verbatim in both the copy and claims using the published changelog.
"""
+++

## Submission notes

- Link directly to the [OpenWiz repository](https://github.com/openwizdev/OpenWiz). Check the Quick start against the release before submitting.
- Write a title in your own words that starts with `Show HN:` and tells a reader what the project does.

## First comment prompts

- What real coordination problem led you to build OpenWiz? Pick one experience you can describe firsthand, such as losing track of which ticket was waiting on a build or a review.
- Which part of the workflow should a reader try first? Walk through approving a small plan and following a ticket to its pull request in GitHub. Describe what each handoff shows.
- Ask for feedback on one thing readers encounter. Where in the quick start or the change review did they need more context?

## Prepared answer notes

- **How can I try it?** The [Quick start](https://github.com/openwizdev/OpenWiz#quick-start) documents the `Install OpenWiz` instruction for a coding agent. Check that those steps match the release before pointing readers to them.
- **Where does the work live?** Specs, tickets and agent status notes live in GitHub issues. Pull requests show the changes and their reviews. Point readers to [How it works](https://github.com/openwizdev/OpenWiz#how-it-works).
- **Do I need CloudRoom?** The installation guide makes CloudRoom optional. Explain the setup for the host you have tried and point to the [installation guide](https://github.com/openwizdev/OpenWiz/blob/main/docs/install.md).
- **What does it cost?** The README describes OpenWiz as free. Model and host charges depend on what the user brings. Use the [README](https://github.com/openwizdev/OpenWiz#quick-start) for the distinction.
