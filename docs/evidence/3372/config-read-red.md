# Loop config regression

The CLI proof in `tests/loops/l6_config.rs` was run against the CLI built from `46a4cc77`, before the parser fix.

```text
cargo test --locked -p openwiz-tests --test loops real_cli_uses_install_operator_and_refuses_unconfigured_or_caller_identity
test l6_config::real_cli_uses_install_operator_and_refuses_unconfigured_or_caller_identity ... FAILED
assertion `left == right` failed: the CLI must refuse invalid checkout configuration without panicking
  left: Some(101)
 right: Some(1)
test result: FAILED. 0 passed; 1 failed
```
