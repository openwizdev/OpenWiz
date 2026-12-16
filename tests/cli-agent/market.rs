use std::ffi::OsString;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};

use openwiz_cli::market::{
    self, GithubAuth, IndexError, IndexSource, LocalProbe, command_on_path_in,
};
use serde_json::{Value, json};

use super::{ROOT, Sandbox, discovered, place, schema};

const REGISTRY_FIXTURE: &str = include_str!("../../contracts/fixtures/market/registry.json");

fn load_market_schema() -> Value {
    let text = fs::read_to_string(Path::new(ROOT).join("contracts/market.v1.schema.json"))
        .expect("market schema");
    serde_json::from_str(&text).expect("market schema JSON")
}

fn load_fixture(name: &str) -> Value {
    let text = fs::read_to_string(Path::new(ROOT).join("contracts/fixtures/market").join(name))
        .expect("market fixture");
    serde_json::from_str(&text).expect("market fixture JSON")
}

struct FakeSource {
    result: Result<Vec<u8>, IndexError>,
    calls: AtomicUsize,
}

impl FakeSource {
    fn ok(body: &str) -> Self {
        Self {
            result: Ok(body.as_bytes().to_vec()),
            calls: AtomicUsize::new(0),
        }
    }

    fn err(err: IndexError) -> Self {
        Self {
            result: Err(err),
            calls: AtomicUsize::new(0),
        }
    }
}

impl IndexSource for FakeSource {
    fn fetch_index(&self) -> Result<Vec<u8>, IndexError> {
        self.calls.fetch_add(1, Ordering::Relaxed);
        self.result.clone()
    }
}

struct FakeProbe {
    path_env: OsString,
    gh_auth: GithubAuth,
    gh_calls: AtomicUsize,
}

impl LocalProbe for FakeProbe {
    fn command_on_path(&self, command: &str) -> bool {
        command_on_path_in(command, &self.path_env)
    }

    fn github_signed_in(&self) -> GithubAuth {
        self.gh_calls.fetch_add(1, Ordering::Relaxed);
        self.gh_auth
    }
}

fn os_args(words: &[&str]) -> Vec<OsString> {
    words.iter().map(OsString::from).collect()
}

#[test]
fn market_schema_lints_and_validates_contract_fixtures() {
    let market_schema = load_market_schema();
    assert_eq!(schema::lint(&market_schema), Vec::<String>::new());

    for name in [
        "search-verified-first.json",
        "search-listed-not-installable.json",
        "search-timeout-unknown.json",
    ] {
        let fixture = load_fixture(name);
        assert_eq!(
            schema::validate(&market_schema, &fixture),
            Vec::<String>::new(),
            "fixture {name} failed schema validation"
        );
    }

    let verified_first = load_fixture("search-verified-first.json");
    let listed = load_fixture("search-listed-not-installable.json");
    let timeout = load_fixture("search-timeout-unknown.json");

    let mut bad_listed = listed.clone();
    bad_listed["hits"][0]["installable"] = json!(true);
    assert!(!schema::validate(&market_schema, &bad_listed).is_empty());

    let mut bad_timeout = timeout.clone();
    bad_timeout["hits"] = json!([]);
    assert!(!schema::validate(&market_schema, &bad_timeout).is_empty());

    let mut bad_complete = listed;
    bad_complete["hits"] = Value::Null;
    assert!(!schema::validate(&market_schema, &bad_complete).is_empty());

    let mut bad_gh = verified_first;
    bad_gh["hits"][0]["local_fit"]["github_backed"] = json!(false);
    bad_gh["hits"][0]["local_fit"]["github_signed_in"] = json!("yes");
    assert!(!schema::validate(&market_schema, &bad_gh).is_empty());
}

#[test]
fn market_search_ranks_verified_first_and_never_marks_listed_installable() {
    let market_schema = load_market_schema();
    let sandbox = Sandbox::new();
    let bin_dir = sandbox.0.join("tools-bin");
    fs::create_dir_all(&bin_dir).unwrap();
    place::place_script(&bin_dir.join("syn-driver"), "#!/bin/sh\nexit 0\n");
    fs::write(bin_dir.join("review"), "not executable\n").unwrap();
    fs::set_permissions(bin_dir.join("review"), fs::Permissions::from_mode(0o644)).unwrap();

    let source = FakeSource::ok(REGISTRY_FIXTURE);
    let probe = FakeProbe {
        path_env: bin_dir.as_os_str().to_os_string(),
        gh_auth: GithubAuth::Yes,
        gh_calls: AtomicUsize::new(0),
    };

    let (mut out, mut err) = (Vec::new(), Vec::new());
    let code = market::run_with(
        &os_args(&["search", "review", "--json"]),
        &source,
        &probe,
        &mut out,
        &mut err,
    );
    assert_eq!(code, 0);
    assert!(err.is_empty());
    assert_eq!(source.calls.load(Ordering::Relaxed), 1, "one index read");
    assert_eq!(probe.gh_calls.load(Ordering::Relaxed), 1, "one gh probe");

    let doc: Value = serde_json::from_slice(&out).unwrap();
    assert_eq!(schema::validate(&market_schema, &doc), Vec::<String>::new());
    assert_eq!(doc, load_fixture("search-verified-first.json"));

    let (mut text_out, mut text_err) = (Vec::new(), Vec::new());
    let text_code = market::run_with(
        &os_args(&["search", "review"]),
        &source,
        &probe,
        &mut text_out,
        &mut text_err,
    );
    assert_eq!(text_code, 0);
    let text = String::from_utf8(text_out).unwrap();
    let verified_pos = text
        .find("[verified] syn-review-driver (installable)")
        .unwrap();
    let listed_pos = text.find("[listed] review (not installable)").unwrap();
    assert!(verified_pos < listed_pos);

    let lint_probe = FakeProbe {
        path_env: bin_dir.as_os_str().to_os_string(),
        gh_auth: GithubAuth::Yes,
        gh_calls: AtomicUsize::new(0),
    };
    let (mut lint_out, mut lint_err) = (Vec::new(), Vec::new());
    let lint_code = market::run_with(
        &os_args(&["search", "lint", "--json"]),
        &source,
        &lint_probe,
        &mut lint_out,
        &mut lint_err,
    );
    assert_eq!(lint_code, 0);
    assert_eq!(
        lint_probe.gh_calls.load(Ordering::Relaxed),
        0,
        "non-GitHub hits must not run gh auth status"
    );
    let lint_doc: Value = serde_json::from_slice(&lint_out).unwrap();
    assert_eq!(
        schema::validate(&market_schema, &lint_doc),
        Vec::<String>::new()
    );
    assert_eq!(lint_doc, load_fixture("search-listed-not-installable.json"));

    let (mut lint_text, mut lint_text_err) = (Vec::new(), Vec::new());
    let _ = market::run_with(
        &os_args(&["search", "lint"]),
        &source,
        &lint_probe,
        &mut lint_text,
        &mut lint_text_err,
    );
    let lint_str = String::from_utf8(lint_text).unwrap();
    assert!(lint_str.contains("[listed] syn-lint-tool (not installable)"));
    assert!(!lint_str.contains("(installable)"));
}

#[test]
fn market_search_timeout_and_malformed_index_report_unknown_never_zero() {
    let market_schema = load_market_schema();
    let probe = FakeProbe {
        path_env: OsString::new(),
        gh_auth: GithubAuth::No,
        gh_calls: AtomicUsize::new(0),
    };

    let timeout = FakeSource::err(IndexError::TimedOut);
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let code = market::run_with(
        &os_args(&["search", "review", "--json"]),
        &timeout,
        &probe,
        &mut out,
        &mut err,
    );
    assert_eq!(code, 1);
    assert_eq!(timeout.calls.load(Ordering::Relaxed), 1, "no retry");
    let doc: Value = serde_json::from_slice(&out).unwrap();
    assert_eq!(schema::validate(&market_schema, &doc), Vec::<String>::new());
    assert_eq!(doc, load_fixture("search-timeout-unknown.json"));

    let (mut text_out, mut text_err) = (Vec::new(), Vec::new());
    let text_code = market::run_with(
        &os_args(&["search", "review"]),
        &timeout,
        &probe,
        &mut text_out,
        &mut text_err,
    );
    assert_eq!(text_code, 1);
    let text = String::from_utf8(text_out).unwrap();
    assert!(text.contains("unknown"));
    assert!(!text.contains("0 hits"));
    assert!(!text.contains("No matching"));

    let duplicate_id = r#"{"contract":"listing.v1","commit":"0123456789abcdef0123456789abcdef01234567","listings":[{"id":"dup-tool","name":"A","summary":"One","tags":["tool"],"url":"https://example.invalid/a","plugs_into":["openwiz"],"publisher":"Syn","stage":"available","status":"listed"},{"id":"dup-tool","name":"B","summary":"Two","tags":["tool"],"url":"https://example.invalid/b","plugs_into":["openwiz"],"publisher":"Syn","stage":"available","status":"listed"}]}"#;
    let dup_key = r#"{"contract":"listing.v1","contract":"listing.v1","commit":"0123456789abcdef0123456789abcdef01234567","listings":[]}"#;
    let bad_status = r#"{"contract":"listing.v1","commit":"0123456789abcdef0123456789abcdef01234567","listings":[{"id":"x-tool","name":"X","summary":"S","tags":["tool"],"url":"https://example.invalid/x","plugs_into":["openwiz"],"publisher":"Syn","stage":"available","status":"experimental"}]}"#;

    for bad_body in [duplicate_id, dup_key, bad_status, "{truncated"] {
        let src = FakeSource::ok(bad_body);
        let (mut bad_out, mut bad_err) = (Vec::new(), Vec::new());
        let bad_code = market::run_with(
            &os_args(&["search", "tool", "--json"]),
            &src,
            &probe,
            &mut bad_out,
            &mut bad_err,
        );
        assert_eq!(bad_code, 1);
        let bad_doc: Value = serde_json::from_slice(&bad_out).unwrap();
        assert_eq!(
            schema::validate(&market_schema, &bad_doc),
            Vec::<String>::new()
        );
        assert_eq!(bad_doc["state"], "unknown");
        assert!(bad_doc["hits"].is_null());
    }
}

#[test]
fn market_search_never_opens_planted_token_files_in_fake_home() {
    let sandbox = Sandbox::new();
    let home = sandbox.0.join("home");
    fs::create_dir_all(home.join(".config/gh")).unwrap();
    fs::create_dir_all(home.join(".ssh")).unwrap();

    let planted_paths = [
        home.join(".openwiz-token"),
        home.join(".netrc"),
        home.join(".git-credentials"),
        home.join(".config/gh/hosts.yml"),
        home.join(".ssh/id_ed25519"),
    ];
    for path in &planted_paths {
        fs::write(path, "SYNTHETIC_PLANTED_TOKEN\n").unwrap();
        fs::set_permissions(path, fs::Permissions::from_mode(0o000)).unwrap();
    }

    let before_atime: Vec<_> = planted_paths
        .iter()
        .map(|p| fs::metadata(p).unwrap().accessed().ok())
        .collect();

    let source = FakeSource::ok(REGISTRY_FIXTURE);
    let probe = FakeProbe {
        path_env: home.as_os_str().to_os_string(),
        gh_auth: GithubAuth::Unknown,
        gh_calls: AtomicUsize::new(0),
    };
    let (mut out, mut err) = (Vec::new(), Vec::new());
    let code = market::run_with(
        &os_args(&["search", "review", "--json"]),
        &source,
        &probe,
        &mut out,
        &mut err,
    );
    assert_eq!(code, 0);
    assert!(!String::from_utf8_lossy(&out).contains("SYNTHETIC_PLANTED_TOKEN"));
    assert!(!String::from_utf8_lossy(&err).contains("SYNTHETIC_PLANTED_TOKEN"));

    let cli_help = sandbox.run(&["market", "search", "--help"]);
    assert_eq!(cli_help.status.code(), Some(0));
    assert!(!sandbox.0.join("calls").exists());

    for (path, before) in planted_paths.iter().zip(before_atime) {
        assert_eq!(fs::metadata(path).unwrap().accessed().ok(), before);
        fs::set_permissions(path, fs::Permissions::from_mode(0o600)).unwrap();
        assert_eq!(
            fs::read_to_string(path).unwrap(),
            "SYNTHETIC_PLANTED_TOKEN\n"
        );
    }

    let src = fs::read_to_string(Path::new(ROOT).join("crates/cli/src/market.rs")).unwrap();
    for forbidden in [
        "File::open",
        "fs::read",
        "OpenOptions",
        ".netrc",
        ".git-credentials",
        "hosts.yml",
        "GH_TOKEN",
        "GITHUB_TOKEN",
    ] {
        assert!(
            !src.contains(forbidden),
            "market.rs must not reference {forbidden}"
        );
    }
}

#[test]
fn market_search_is_in_help_agent_and_cli_help() {
    let catalogue = discovered();
    let commands = catalogue["commands"].as_array().unwrap();
    let entry = commands
        .iter()
        .find(|c| c["name"] == "market.search")
        .expect("help --agent must list market.search");
    assert_eq!(entry["argv"], json!(["market", "search"]));
    assert_eq!(entry["flags"], json!(["--json", "--help"]));
    assert_eq!(entry["results"][0]["schema"], "openwiz.market.v1");
    assert_eq!(
        entry["results"][0]["reference"],
        "contracts/market.v1.schema.json#/$defs/search_report"
    );

    let sandbox = Sandbox::new();
    let help = sandbox.run(&["--help"]);
    assert_eq!(help.status.code(), Some(0));
    let text = String::from_utf8(help.stdout).unwrap();
    assert!(
        text.contains("openwiz market search <need> [--json]"),
        "help missing market search usage: {text}"
    );
}

#[test]
fn market_search_help_and_usage_errors_keep_cli_contract() {
    let sandbox = Sandbox::new();

    let help = sandbox.run(&["market", "search", "--help"]);
    assert_eq!(help.status.code(), Some(0));
    let help_text = String::from_utf8(help.stdout).unwrap();
    assert!(help_text.contains("market search <need> [--json]"));

    let help_json = sandbox.run(&["market", "search", "--help", "--json"]);
    assert_eq!(help_json.status.code(), Some(0));
    let help_doc: Value = serde_json::from_slice(&help_json.stdout).unwrap();
    assert_eq!(help_doc["schema"], "openwiz.cli-help.v1");

    for bad in [
        &["market"][..],
        &["market", "search"][..],
        &["market", "search", "   "][..],
        &["market", "search", "review", "extra"][..],
        &["market", "search", "review", "--bogus"][..],
        &["market", "search", "review", "--json", "--json"][..],
    ] {
        let out = sandbox.run(bad);
        assert_eq!(out.status.code(), Some(2), "expected exit 2 for {bad:?}");
        if !bad.contains(&"--json") {
            assert!(
                out.stdout.is_empty(),
                "text usage error wrote stdout for {bad:?}"
            );
        }
    }

    let bad_json = sandbox.run(&["market", "search", "--json"]);
    assert_eq!(bad_json.status.code(), Some(2));
    let err_doc: Value = serde_json::from_slice(&bad_json.stdout).unwrap();
    assert_eq!(err_doc["schema"], "openwiz.cli-error.v1");
    assert!(!sandbox.0.join("calls").exists());
}
