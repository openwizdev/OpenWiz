# Status report v1

`openwiz status --json` emits one UTF-8 object with `schema` equal to
`openwiz.status.v1`. Reject repeated keys at every depth before applying
[the schema](status.v1.schema.json) with date-time format checking.
Only the listed fields are allowed. Each is required in its variant.

- `read` is `{"state":"complete"}` or `{"state":"incomplete","reason":"Ticket read capped"}`
  with a nonblank explanation. Use neutral text without customer names.
- `page.offset` counts skipped spec rows. `page.limit` is 1 through 100
  (default 10 per [#6320](https://github.com/openwizdev/OpenWiz/issues/6320)).
  `page.total` counts all matching specs before paging.
- `specs` holds at most the requested limit of matching rows, possibly
  [none](fixtures/status/empty.json). Each row identifies a spec by
  `repo` (owner/name) and `spec` (positive issue number). `title_len_capped`
  holds the first 120 Unicode code points of the title or the whole
  shorter title. `last_activity` is an RFC 3339 timestamp or `"unknown"`.
- `tickets` counts merged tickets, all tickets, tickets in review, building,
  waiting and needing the owner (`merged`, `total`, `review`, `building`,
  `waiting`, `needs_owner`). `agents_running` counts running agents here.

Report a measured count as a nonnegative integer. On a failed or capped
read, mark the report incomplete and use the literal string `"unknown"`
for each affected count, including the page total if unread. Preserve
known counts, including zero. Never substitute a partial tally. See the
[mixed row](fixtures/status/report.json). Producers enforce the requested
page length and which counts the source actually established.

Run `python3 -I contracts/fixtures/status/test_fixtures.py` with Python
jsonschema (Draft 2020-12).
