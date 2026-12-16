use std::ffi::OsString;
use std::fs;
use std::os::unix::ffi::OsStringExt;
use std::path::Path;
use std::process::{Command, Stdio};

use serde_json::Value;

use crate::{ROOT, Sandbox, dirs, discovered, fixture_cli, schema};

fn is_short_commit(token: &str) -> bool {
    token == "unavailable"
        || (token.len() == 7
            && token
                .bytes()
                .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)))
}

fn parse_version_output(stdout: &[u8]) -> (String, String, String) {
    let text = std::str::from_utf8(stdout).expect("version output must be UTF-8");
    assert_eq!(text.bytes().filter(|&b| b == b'\n').count(), 1, "{text:?}");
    let line = text.strip_suffix('\n').expect("trailing newline");
    let rest = line.strip_prefix("openwiz ").expect("openwiz prefix");
    let (version, rest) = rest.split_once(" (").expect("commit parens");
    let (commit, kind) = rest.split_once(") ").expect("build kind");
    (version.to_owned(), commit.to_owned(), kind.to_owned())
}

fn os(args: &[&str]) -> Vec<OsString> {
    args.iter().map(OsString::from).collect()
}

fn run_bin(bin: &Path, args: &[&str], cwd: &Path) -> std::process::Output {
    Command::new(bin)
        .args(args)
        .env_clear()
        .current_dir(cwd)
        .stdin(Stdio::null())
        .output()
        .unwrap()
}

#[test]
fn version_long_and_short_flags_print_version_commit_and_build_kind_and_read_nothing() {
    let sandbox = Sandbox::new();
    let empty_cwd = sandbox.0.join("empty-cwd");
    dirs::private_dir(&empty_cwd).unwrap();

    let mut outputs = Vec::new();
    for flag in ["--version", "-V"] {
        let out = Command::new(fixture_cli())
            .arg(flag)
            .env_clear()
            .env("PATH", sandbox.0.join("bin"))
            .env("HOME", sandbox.0.join("home"))
            .env("OPENWIZ_STATE_DIR", sandbox.0.join("state"))
            .env("OPENWIZ_FIXTURE_PROGRAM", sandbox.0.join("bin/room-cli"))
            .env("CP1_CALLS", sandbox.0.join("calls"))
            .current_dir(&empty_cwd)
            .stdin(Stdio::null())
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(0), "{flag}");
        assert!(out.stderr.is_empty(), "{flag} stderr must be empty");
        let (version, commit, kind) = parse_version_output(&out.stdout);
        assert_eq!(version, env!("CARGO_PKG_VERSION"), "{flag}");
        assert!(is_short_commit(&commit), "unexpected commit {commit:?}");
        assert!(matches!(kind.as_str(), "source build" | "release build"));
        outputs.push(out.stdout);
    }

    assert_eq!(outputs[0], outputs[1], "--version and -V must match");
    assert!(!sandbox.0.join("calls").exists());
    assert!(!sandbox.0.join("state").exists());
    assert!(!sandbox.0.join("home").exists());
    assert_eq!(fs::read_dir(&empty_cwd).unwrap().count(), 0);
}

#[test]
fn version_preserves_existing_state_and_rejects_extra_arguments_before_discovery() {
    let sandbox = Sandbox::new();
    dirs::private_dir(sandbox.0.join("state")).unwrap();
    fs::write(sandbox.0.join("state/sentinel"), b"existing state\n").unwrap();

    assert_eq!(sandbox.run(&["--version"]).status.code(), Some(0));
    assert_eq!(
        fs::read(sandbox.0.join("state/sentinel")).unwrap(),
        b"existing state\n"
    );
    assert_eq!(fs::read_dir(sandbox.0.join("state")).unwrap().count(), 1);

    let invalid_utf8 = vec![OsString::from("--version"), OsString::from_vec(vec![0xff])];
    for args in [
        os(&["--version", "extra"]),
        os(&["-V", "extra"]),
        os(&["-V", "--help"]),
        invalid_utf8,
    ] {
        let out = sandbox.run_os(&args);
        assert_eq!(out.status.code(), Some(2), "{args:?}");
        assert!(out.stdout.is_empty(), "{args:?}");
        assert!(out.stderr.starts_with(b"openwiz:"), "{args:?}");
    }
    assert!(!sandbox.0.join("calls").exists());
    assert!(!sandbox.0.join("home").exists());
    assert_eq!(
        fs::read(sandbox.0.join("state/sentinel")).unwrap(),
        b"existing state\n"
    );
}

#[test]
fn version_is_listed_in_help_and_agent_catalogue() {
    let sandbox = Sandbox::new();
    let help = sandbox.run(&["--help"]);
    assert_eq!(help.status.code(), Some(0));
    assert!(
        std::str::from_utf8(&help.stdout)
            .unwrap()
            .contains("openwiz --version | -V")
    );

    let catalogue = discovered();
    let form = catalogue["commands"]
        .as_array()
        .unwrap()
        .iter()
        .find(|entry| entry["name"] == "version")
        .expect("help --agent must list version");
    assert_eq!(form["argv"], serde_json::json!(["--version"]));
    assert_eq!(form["aliases"], serde_json::json!([["-V"]]));
    assert_eq!(form["effects"], serde_json::json!(["none"]));
    assert_eq!(form["sources"], serde_json::json!([]));
    assert_eq!(form["json"], Value::Bool(false));
}

#[test]
fn version_formatting_distinguishes_release_and_source_builds_and_handles_missing_commit() {
    let sha = "0123456789abcdef0123456789abcdef01234567";
    assert_eq!(
        openwiz_cli::version::format_line("0.1.4", sha, false, true),
        "openwiz 0.1.4 (0123456) release build\n"
    );
    assert_eq!(
        openwiz_cli::version::format_line("0.1.4", sha, false, false),
        "openwiz 0.1.4 (0123456) source build\n"
    );
    assert_eq!(
        openwiz_cli::version::format_line("0.1.4", sha, true, true),
        "openwiz 0.1.4 (0123456) source build\n"
    );
    assert_eq!(
        openwiz_cli::version::format_line("0.0.1-dev", sha, false, true),
        "openwiz 0.0.1-dev (0123456) source build\n"
    );
    for bad in [
        "",
        "unavailable",
        "0123456",
        "0123456789ABCDEF0123456789ABCDEF01234567",
        "zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz",
    ] {
        assert_eq!(
            openwiz_cli::version::format_line("0.1.4", bad, false, true),
            "openwiz 0.1.4 (unavailable) release build\n",
            "bad commit {bad:?}"
        );
    }
}

#[test]
fn version_handles_write_failure_and_safe_retry_without_corrupting_output() {
    struct FailingWriter;
    impl std::io::Write for FailingWriter {
        fn write(&mut self, _buf: &[u8]) -> std::io::Result<usize> {
            Err(std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "synthetic broken pipe",
            ))
        }
        fn flush(&mut self) -> std::io::Result<()> {
            Ok(())
        }
    }

    let args = os(&["--version"]);
    let mut err = Vec::new();
    assert_eq!(
        openwiz_cli::version::run(&args, &mut FailingWriter, &mut err),
        openwiz_cli::EXIT_READ_FAILED
    );
    assert_eq!(
        std::str::from_utf8(&err).unwrap(),
        "openwiz: could not write output\n"
    );

    let (mut out, mut retry_err) = (Vec::new(), Vec::new());
    assert_eq!(
        openwiz_cli::version::run(&args, &mut out, &mut retry_err),
        openwiz_cli::EXIT_OK
    );
    assert!(retry_err.is_empty());
    assert_eq!(
        std::str::from_utf8(&out).unwrap(),
        openwiz_cli::version::render()
    );
}

#[test]
fn compiled_openwiz_binary_version_agrees_with_build_identity() {
    let target = Path::new(env!("CARGO_TARGET_TMPDIR")).parent().unwrap();
    let build = Command::new(env!("CARGO"))
        .args(["build", "--locked", "-p", "openwiz-cli", "--bin", "openwiz"])
        .arg("--target-dir")
        .arg(target)
        .current_dir(ROOT)
        .output()
        .unwrap();
    assert!(
        build.status.success(),
        "{}",
        String::from_utf8_lossy(&build.stderr)
    );
    let bin = target
        .join("debug")
        .join(format!("openwiz{}", std::env::consts::EXE_SUFFIX));
    let sandbox = Sandbox::new();
    let empty_cwd = sandbox.0.join("empty-bin-cwd");
    dirs::private_dir(&empty_cwd).unwrap();

    let id_out = run_bin(&bin, &["--build-identity"], &empty_cwd);
    assert_eq!(id_out.status.code(), Some(0));
    let id_json: Value = serde_json::from_slice(&id_out.stdout).unwrap();

    let ver_out = run_bin(&bin, &["--version"], &empty_cwd);
    assert_eq!(ver_out.status.code(), Some(0));
    assert!(ver_out.stderr.is_empty());
    let (version, commit, kind) = parse_version_output(&ver_out.stdout);
    assert_eq!(version, id_json["version"].as_str().unwrap());
    let source = id_json["source"].as_str().unwrap();
    assert_eq!(commit, openwiz_cli::version::short_commit(source));
    assert_eq!(kind, "source build");
    for flag in ["--version", "-V"] {
        let err_out = run_bin(&bin, &[flag, "--json"], &empty_cwd);
        assert_eq!(err_out.status.code(), Some(2));
        let doc: Value = serde_json::from_slice(&err_out.stdout).unwrap();
        assert_eq!(doc["schema"], "openwiz.cli-error.v1");
        assert_eq!(doc["command"], "version");
    }
    assert_eq!(fs::read_dir(&empty_cwd).unwrap().count(), 0);
}

#[test]
fn version_usage_errors_emit_cli_error_json_only_on_genuine_json_option() {
    let sandbox = Sandbox::new();
    let contract: Value = serde_json::from_str(
        &fs::read_to_string(Path::new(ROOT).join("contracts/cli.v1.schema.json")).unwrap(),
    )
    .unwrap();
    for args in [
        os(&["--version", "--json"]),
        os(&["-V", "--json"]),
        os(&["--version", "extra", "--json"]),
        os(&["-V", "--help", "--json"]),
        vec![
            OsString::from("--version"),
            OsString::from_vec(vec![0xff]),
            OsString::from("--json"),
        ],
        vec![
            OsString::from("-V"),
            OsString::from("--json"),
            OsString::from_vec(vec![0xff]),
        ],
    ] {
        let out = sandbox.run_os(&args);
        assert_eq!(out.status.code(), Some(2), "{args:?}");
        assert!(out.stderr.starts_with(b"openwiz:"), "{args:?}");
        assert!(out.stdout.ends_with(b"\n"), "{args:?}: {:?}", out.stdout);
        let doc: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(schema::validate(&contract, &doc), Vec::<String>::new());
        assert_eq!(doc["schema"], "openwiz.cli-error.v1");
        assert_eq!(doc["command"], "version");
        assert_eq!(doc["exit_code"], 2);
        assert_eq!(doc["error"]["kind"], "usage");
    }
    for args in [
        &["--version", "--", "--json"][..],
        &["-V", "--", "--json"][..],
        &["--version", "--json=true"][..],
        &["-V", "--json=true"][..],
    ] {
        let out = sandbox.run(args);
        assert_eq!(out.status.code(), Some(2), "{args:?}");
        assert!(out.stdout.is_empty(), "{args:?}: {:?}", out.stdout);
        assert!(out.stderr.starts_with(b"openwiz:"), "{args:?}");
    }
    assert!(!sandbox.0.join("calls").exists());
    assert!(!sandbox.0.join("state").exists());
    assert!(!sandbox.0.join("home").exists());
}

fn skip_rust_non_code(bytes: &[u8], i: usize) -> Option<usize> {
    if bytes[i] == b'/' && i + 1 < bytes.len() && bytes[i + 1] == b'/' {
        let mut j = i + 2;
        while j < bytes.len() && bytes[j] != b'\n' {
            j += 1;
        }
        return Some(j);
    }
    if bytes[i] == b'/' && i + 1 < bytes.len() && bytes[i + 1] == b'*' {
        let mut j = i + 2;
        let mut depth = 1usize;
        while j + 1 < bytes.len() && depth > 0 {
            if bytes[j] == b'/' && bytes[j + 1] == b'*' {
                depth += 1;
                j += 2;
            } else if bytes[j] == b'*' && bytes[j + 1] == b'/' {
                depth -= 1;
                j += 2;
            } else {
                j += 1;
            }
        }
        return Some(if depth == 0 { j } else { bytes.len() });
    }
    if bytes[i] == b'"' {
        let mut j = i + 1;
        while j < bytes.len() {
            if bytes[j] == b'\\' {
                j += 2;
            } else if bytes[j] == b'"' {
                return Some(j + 1);
            } else {
                j += 1;
            }
        }
        return Some(bytes.len());
    }
    if bytes[i] == b'\'' {
        if i + 2 < bytes.len() && bytes[i + 1] == b'\\' {
            let mut j = i + 2;
            while j < bytes.len() && bytes[j] != b'\'' {
                j += 1;
            }
            return Some((j + 1).min(bytes.len()));
        }
        if i + 2 < bytes.len() && bytes[i + 2] == b'\'' {
            return Some(i + 3);
        }
    }
    None
}

fn extract_version_module(lib_rs: &str) -> Result<&str, &'static str> {
    const HEADER: &str = "pub mod version {";
    let bytes = lib_rs.as_bytes();
    let mut i = 0;
    let mut start = None;
    while i < bytes.len() {
        if let Some(next) = skip_rust_non_code(bytes, i) {
            i = next;
            continue;
        }
        let at_line_start = i == 0 || bytes[i - 1] == b'\n';
        if at_line_start && lib_rs[i..].starts_with(HEADER) {
            start = Some(i);
            break;
        }
        i += 1;
    }
    let start = start.ok_or("missing `pub mod version {`")?;
    let mut depth = 0usize;
    let mut j = start + HEADER.len() - 1;
    while j < bytes.len() {
        if let Some(next) = skip_rust_non_code(bytes, j) {
            j = next;
            continue;
        }
        match bytes[j] {
            b'{' => depth += 1,
            b'}' => {
                depth -= 1;
                if depth == 0 {
                    return Ok(&lib_rs[start..=j]);
                }
            }
            _ => {}
        }
        j += 1;
    }
    Err("unclosed `pub mod version` block")
}

fn assert_version_module_extractor(lib_rs: &str) -> &str {
    assert!(extract_version_module("").is_err());
    assert!(extract_version_module("pub fn other() {}").is_err());
    assert!(extract_version_module("pub mod version { fn unclosed() {").is_err());
    let sample = "// pub mod version { }\n/* pub mod version { } */\npub mod version { fn f() { let _ = \"}\"; let _ = '}'; /* } */ } }\nfn after() {}\n";
    assert_eq!(
        extract_version_module(sample),
        Ok("pub mod version { fn f() { let _ = \"}\"; let _ = '}'; /* } */ } }")
    );
    let block = extract_version_module(lib_rs).expect("crates/cli/src/lib.rs version module");
    assert!(block.starts_with("pub mod version {") && block.ends_with('}'));
    assert!(block.contains("option_env!(\"OPENWIZ_RELEASE_BUILD\")"));
    assert!(block.contains("cfg!(debug_assertions)"));
    block
}

#[test]
fn stable_release_profile_builds_distinguish_source_from_explicit_packaged_release() {
    assert_eq!(openwiz_cli::EXIT_OK, 0);
    assert_eq!(openwiz_cli::EXIT_READ_FAILED, 1);
    assert_eq!(openwiz_cli::EXIT_USAGE, 2);

    let root = Path::new(ROOT);
    let cli_manifest = fs::read_to_string(root.join("crates/cli/Cargo.toml")).unwrap();
    assert!(cli_manifest.contains("name = \"openwiz-cli\""));
    assert!(cli_manifest.contains("edition.workspace = true"));
    let cli_main = fs::read_to_string(root.join("crates/cli/src/main.rs")).unwrap();
    assert!(cli_main.contains("openwiz_cli::version::run"));
    assert!(!cli_main.contains("OPENWIZ_RELEASE_BUILD"));
    assert!(!cli_main.contains("debug_assertions"));

    let lib_rs = fs::read_to_string(root.join("crates/cli/src/lib.rs")).unwrap();
    let version_mod = assert_version_module_extractor(&lib_rs);

    let sandbox = Sandbox::new();
    let (cli_dir, target, empty_cwd) = (
        sandbox.0.join("ws/crates/cli"),
        sandbox.0.join("target"),
        sandbox.0.join("empty-cwd"),
    );
    dirs::private_dir_all(cli_dir.join("src")).unwrap();
    dirs::private_dir(&empty_cwd).unwrap();
    fs::copy(root.join("crates/cli/build.rs"), cli_dir.join("build.rs")).unwrap();
    fs::write(
        cli_dir.join("Cargo.toml"),
        "[package]\nname = \"openwiz-cli\"\nversion = \"0.1.4\"\nedition = \"2024\"\n\n[workspace]\n",
    )
    .unwrap();
    fs::write(
        cli_dir.join("src/main.rs"),
        format!(
            "use std::ffi::OsString;\nuse std::io;\nuse std::process::ExitCode;\n\n\
             pub const EXIT_OK: i32 = 0;\npub const EXIT_READ_FAILED: i32 = 1;\npub const EXIT_USAGE: i32 = 2;\n\n\
             {version_mod}\n\n\
             fn main() -> ExitCode {{\n\
                 let args: Vec<OsString> = std::env::args_os().skip(1).collect();\n\
                 let code = version::run(&args, &mut io::stdout().lock(), &mut io::stderr().lock());\n\
                 ExitCode::from(u8::try_from(code).unwrap_or(1))\n\
             }}\n"
        ),
    )
    .unwrap();

    let sha = "0123456789abcdef0123456789abcdef01234567";
    let bin = target
        .join("release")
        .join(format!("openwiz-cli{}", std::env::consts::EXE_SUFFIX));

    let bad_build = Command::new(env!("CARGO"))
        .args(["build", "--offline", "--release", "--bin", "openwiz-cli"])
        .arg("--target-dir")
        .arg(&target)
        .current_dir(&cli_dir)
        .env("OPENWIZ_SERVICE_BUILD", "not-a-sha")
        .env_remove("OPENWIZ_RELEASE_BUILD")
        .output()
        .unwrap();
    assert!(!bad_build.status.success());
    assert!(
        String::from_utf8_lossy(&bad_build.stderr).contains("OPENWIZ_SERVICE_BUILD"),
        "{}",
        String::from_utf8_lossy(&bad_build.stderr)
    );
    assert!(!bin.exists());
    assert_eq!(fs::read_dir(&empty_cwd).unwrap().count(), 0);

    for (signal, expected_kind) in [
        (None, "source build"),
        (Some("1"), "release build"),
        (Some("0"), "source build"),
    ] {
        let mut cmd = Command::new(env!("CARGO"));
        cmd.args(["build", "--offline", "--release", "--bin", "openwiz-cli"])
            .arg("--target-dir")
            .arg(&target)
            .current_dir(&cli_dir)
            .env("OPENWIZ_SERVICE_BUILD", sha)
            .env_remove("OPENWIZ_RELEASE_BUILD");
        if let Some(value) = signal {
            cmd.env("OPENWIZ_RELEASE_BUILD", value);
        }
        let build = cmd.output().unwrap();
        assert!(
            build.status.success(),
            "{}",
            String::from_utf8_lossy(&build.stderr)
        );
        for flag in ["--version", "-V"] {
            let out = run_bin(&bin, &[flag], &empty_cwd);
            assert_eq!(out.status.code(), Some(0));
            assert!(out.stderr.is_empty());
            assert_eq!(
                std::str::from_utf8(&out.stdout).unwrap(),
                format!("openwiz 0.1.4 (0123456) {expected_kind}\n"),
                "signal={signal:?} flag={flag}"
            );
        }
    }
    assert_eq!(fs::read_dir(&empty_cwd).unwrap().count(), 0);
}
