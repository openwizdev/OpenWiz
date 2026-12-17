# Doctor report v1

`openwiz doctor --json` emits one UTF-8 object with `schema` equal to
`openwiz.doctor.v1` and a nonempty `checks` array. Reject duplicate keys
at every depth before applying [the schema](doctor.v1.schema.json).
All fields are required and objects are closed.

Each check identifies its subject by `id`. The [example](fixtures/doctor/report.json)
shows all nine subjects. As specified in [#6319](https://github.com/openwizdev/OpenWiz/issues/6319),
`path` checks the binary, `state-dir` and `state-files` check local storage,
`git`, `gh` and `agents` check availability, `gh-login` checks sign-in,
`settings` checks parsing and `skills` checks installation.

`state` is `ok` for a pass, `warn` for a concern, `fail` for a confirmed
failure or `unknown` when verification was impossible. Choose `detail`
from the schema's fixed phrases. Never interpolate tokens, environment
values, file contents or tool output, even in errors.

Use `fix: null` when there is no suggestion. Otherwise `fix.kind` tells
how to interpret the display string `fix.command`. A `manual` fix gives
instructions and a `command` fix suggests a command to the user. Only
`state-dir` and `state-files` may offer `auto`. The report grants no
permission to apply a fix. Readers must never execute the string.

Run `python3 -I contracts/fixtures/doctor/test_fixtures.py` with Python
jsonschema (Draft 2020-12).
