Head before the fix: ef26a05
Command: python3 -I tools/install/drivers/test_fetch.py ReadmeTests FetchTests.test_invalid_readme_is_refused_before_add_or_update
Exit status: 1. Ran 3 tests. FAILED (failures=132).

The parser returned a declaration for 64 control characters in Login and
64 in Abilities. Both blank Login variants returned declarations too.
The plain UTF-8 README with CRLF passed.
The listed add and update both reached consent with the invalid declaration.
Both subtests expected the README refusal and received the consent refusal.
