use std::ffi::OsString;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicUsize, Ordering};

use openwiz_cli::market::{
    self, GithubAuth, IndexError, IndexSource, LocalProbe, SystemProbe, command_on_path_in,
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

    let sandbox = Sandbox::new();
    let state_file = sandbox.0.join("existing-state.txt");
    fs::write(&state_file, "preserve-me\n").unwrap();
    let ok_src = FakeSource::ok(REGISTRY_FIXTURE);
    let (mut retry_out, mut retry_err) = (Vec::new(), Vec::new());
    let retry_code = market::run_with(
        &os_args(&["search", "lint", "--json"]),
        &ok_src,
        &probe,
        &mut retry_out,
        &mut retry_err,
    );
    assert_eq!(retry_code, 0);
    let retry_doc: Value = serde_json::from_slice(&retry_out).unwrap();
    assert_eq!(retry_doc["state"], "complete");
    assert_eq!(fs::read_to_string(&state_file).unwrap(), "preserve-me\n");
}

#[test]
fn market_search_accepts_producer_shape_maps_harnesses_and_detects_github_proofs() {
    let market_schema = load_market_schema();
    let producer_index = json!({
        "contract": "listing.v1",
        "commit": "0123456789abcdef0123456789abcdef01234567",
        "listings": [
            {
                "id": "boat-dev",
                "name": "boat.dev",
                "summary": "Verified sandbox driver through boat CLI.",
                "tags": ["driver", "sandbox"],
                "url": "https://boat.dev",
                "plugs_into": "OpenWiz driver v1",
                "publisher": "openwizdev",
                "stage": "available",
                "status": "verified",
                "proof": {
                    "receipt": {
                        "date": "2026-11-20",
                        "path": "receipts/boat-dev/syn.txt",
                        "url": "https://github.com/synthetic-owner/syn-market/blob/abc/receipts/boat-dev/syn.txt"
                    }
                }
            },
            {
                "id": "gemini-cli",
                "name": "Gemini CLI",
                "summary": "Gemini CLI harness for OpenWiz local driver.",
                "tags": ["harness", "cli"],
                "url": "https://github.com/synthetic-owner/syn-gemini-cli",
                "plugs_into": "OpenWiz local driver",
                "publisher": "synthetic-owner",
                "stage": "being-built",
                "status": "listed"
            },
            {
                "id": "cursor-cli",
                "name": "Cursor CLI",
                "summary": "Cursor agent harness.",
                "tags": ["harness", "cli"],
                "url": "https://example.invalid/cursor",
                "plugs_into": "OpenWiz local driver",
                "publisher": "synthetic-owner",
                "stage": "available",
                "status": "listed"
            },
            {
                "id": "syn-skill-url",
                "name": "Synthetic Skill URL",
                "summary": "Skill with non-GitHub landing page and GitHub proof.skill.url.",
                "tags": ["skill", "review"],
                "url": "https://example.invalid/skill",
                "plugs_into": "OpenWiz skill",
                "publisher": "synthetic-owner",
                "stage": "available",
                "status": "verified",
                "proof": {
                    "skill": {
                        "check": "ok",
                        "url": "https://github.com/synthetic-owner/syn-skills/tree/main/skills/syn"
                    }
                }
            }
        ]
    })
    .to_string();

    let sandbox = Sandbox::new();
    let bin_dir = sandbox.0.join("harnesses-bin");
    fs::create_dir_all(&bin_dir).unwrap();
    for exe in ["gemini", "boat", "agent"] {
        place::place_script(&bin_dir.join(exe), "#!/bin/sh\nexit 0\n");
    }

    let source = FakeSource::ok(&producer_index);
    let probe = FakeProbe {
        path_env: bin_dir.as_os_str().to_os_string(),
        gh_auth: GithubAuth::Yes,
        gh_calls: AtomicUsize::new(0),
    };

    for (query, expected_id, expected_cmd, expected_gh) in [
        ("gemini-cli", "gemini-cli", Some("gemini"), true),
        ("boat-dev", "boat-dev", Some("boat"), true),
        ("cursor-cli", "cursor-cli", Some("agent"), false),
        ("syn-skill-url", "syn-skill-url", None, true),
    ] {
        let (mut out, mut err) = (Vec::new(), Vec::new());
        let code = market::run_with(
            &os_args(&["search", query, "--json"]),
            &source,
            &probe,
            &mut out,
            &mut err,
        );
        assert_eq!(
            code,
            0,
            "query {query} failed: {}",
            String::from_utf8_lossy(&out)
        );
        let doc: Value = serde_json::from_slice(&out).unwrap();
        assert_eq!(schema::validate(&market_schema, &doc), Vec::<String>::new());
        let hit = &doc["hits"][0];
        assert_eq!(hit["id"], expected_id);
        assert_eq!(hit["local_fit"]["command"], json!(expected_cmd));
        assert_eq!(
            hit["local_fit"]["on_path"],
            if expected_cmd.is_some() {
                "yes"
            } else {
                "not_applicable"
            }
        );
        assert_eq!(hit["local_fit"]["github_backed"], expected_gh);
        assert_eq!(
            hit["local_fit"]["github_signed_in"],
            if expected_gh { "yes" } else { "not_applicable" }
        );
    }

    let drivers = sandbox.0.join("driver bin");
    fs::create_dir(&drivers).unwrap();
    let driver_probe = FakeProbe {
        path_env: drivers.clone().into_os_string(),
        gh_auth: GithubAuth::Yes,
        gh_calls: AtomicUsize::new(0),
    };
    let script = "#!/bin/sh\nexit 1\n";
    for exe in ["sprite", "gh"] {
        place::place_script(&drivers.join(exe), script);
    }
    let (mut out, mut err) = (Vec::new(), Vec::new());
    assert_eq!(
        market::run_with(
            &os_args(&["search", "fly-sprites", "--json"]),
            &FakeSource::err(IndexError::TimedOut),
            &driver_probe,
            &mut out,
            &mut err,
        ),
        1
    );

    let mut mismatches = Vec::new();
    for installed in [true, false] {
        if !installed {
            for exe in ["sprite", "gh"] {
                let path = drivers.join(exe);
                assert_eq!(fs::read_to_string(&path).unwrap(), script);
                fs::remove_file(path).unwrap();
            }
        }
        for (id, driver, command) in [
            ("fly-sprites", "sprites", "sprite"),
            ("codespaces", "codespaces", "gh"),
        ] {
            let mut listing = json!({
                "id": id, "name": id, "summary": "Sandbox driver.",
                "tags": ["driver"], "url": "https://example.invalid/driver",
                "plugs_into": "OpenWiz driver v1", "publisher": "synthetic-owner",
                "stage": "available", "status": "listed"
            });
            for packaged in [false, true] {
                if packaged {
                    listing["package"] = json!({"driver": driver});
                }
                let mut index: Value = serde_json::from_str(&producer_index).unwrap();
                index["listings"]
                    .as_array_mut()
                    .unwrap()
                    .push(listing.clone());
                let (mut out, mut err) = (Vec::new(), Vec::new());
                assert_eq!(
                    market::run_with(
                        &os_args(&["search", id, "--json"]),
                        &FakeSource::ok(&index.to_string()),
                        &driver_probe,
                        &mut out,
                        &mut err,
                    ),
                    0
                );
                let doc: Value = serde_json::from_slice(&out).unwrap();
                assert_eq!(schema::validate(&market_schema, &doc), Vec::<String>::new());
                assert_eq!(doc["hits"].as_array().unwrap().len(), 1);
                let hit = &doc["hits"][0];
                assert_eq!(hit["id"], id);
                let fit = &hit["local_fit"];
                let expected = if installed { "yes" } else { "no" };
                if fit["command"] != command || fit["on_path"] != expected {
                    mismatches.push(format!(
                        "{id} packaged={packaged} expected {command} {expected}, got {fit}"
                    ));
                }
            }
        }
    }
    assert!(mismatches.is_empty(), "{}", mismatches.join("\n"));

    for bad_need in ["lint\n", "\tlint", "lint\r", "li\x00nt"] {
        assert!(
            market::parse(&os_args(&["search", bad_need])).is_err(),
            "control char in {bad_need:?} must be refused before trim"
        );
    }
}

#[cfg(target_os = "linux")]
#[test]
fn market_search_real_system_probe_never_opens_planted_token_files() {
    if let Some(out_path) = std::env::var_os("OPENWIZ_MARKET_R2_OUT") {
        let source = FakeSource::ok(REGISTRY_FIXTURE);
        let (mut out, mut err) = (Vec::new(), Vec::new());
        let code = market::run_with(
            &os_args(&["search", "review", "--json"]),
            &source,
            &SystemProbe,
            &mut out,
            &mut err,
        );
        assert_eq!(code, 0, "stderr={}", String::from_utf8_lossy(&err));
        fs::write(out_path, out).unwrap();
        return;
    }

    let sandbox = Sandbox::new();
    let home = sandbox.0.join("fake-home");
    let gh_cfg = sandbox.0.join("custom-gh-cfg");
    let xdg_cfg = sandbox.0.join("custom-xdg");
    let empty_home = sandbox.0.join("no-hosts-home");
    for d in [
        home.join(".config/gh"),
        home.join(".ssh"),
        gh_cfg.clone(),
        xdg_cfg.join("gh"),
        empty_home.join(".config/gh"),
        empty_home.join(".ssh"),
    ] {
        fs::create_dir_all(d).unwrap();
    }

    let planted_all = [
        home.join(".config/gh/hosts.yml"),
        home.join(".openwiz-token"),
        home.join(".netrc"),
        home.join(".git-credentials"),
        home.join(".ssh/id_ed25519"),
        gh_cfg.join("hosts.yml"),
        xdg_cfg.join("gh/hosts.yml"),
        empty_home.join(".openwiz-token"),
        empty_home.join(".netrc"),
        empty_home.join(".git-credentials"),
        empty_home.join(".ssh/id_ed25519"),
    ];
    for path in &planted_all {
        let content = if path.file_name().is_some_and(|n| n == "hosts.yml") {
            "github.com:\n  user: synthetic-user\n  oauth_token: SYNTHETIC_PLANTED_TOKEN\n"
        } else {
            "SYNTHETIC_PLANTED_TOKEN\n"
        };
        fs::write(path, content).unwrap();
    }

    let exe = std::env::current_exe().unwrap();
    let path_env =
        std::env::var_os("PATH").unwrap_or_else(|| OsString::from("/usr/local/bin:/usr/bin:/bin"));
    let watch_script = r#"
import ctypes, json, os, struct, subprocess, sys
libc = ctypes.CDLL("libc.so.6", use_errno=True)
IN_OPEN = 0x00000020
IN_NONBLOCK = 0x800
fd = libc.inotify_init1(IN_NONBLOCK)
assert fd >= 0
cfg = json.loads(sys.argv[1])
wds = {}
for p in cfg["watch"]:
    wd = libc.inotify_add_watch(fd, p.encode(), IN_OPEN)
    assert wd >= 0, p
    wds[wd] = p
r = subprocess.run(cfg["cmd"], env=cfg["env"], stdin=subprocess.DEVNULL, capture_output=True, text=True)
opened = []
try:
    buf = os.read(fd, 65536)
except BlockingIOError:
    buf = b""
os.close(fd)
off = 0
while off + 16 <= len(buf):
    wd, mask, cookie, length = struct.unpack_from("iIII", buf, off)
    off += 16 + length
    if wd in wds:
        opened.append(wds[wd])
print(json.dumps({"rc": r.returncode, "opened": opened, "stdout": r.stdout, "stderr": r.stderr}))
"#;

    let cases = [
        (
            "home-hosts",
            vec![("HOME", home.display().to_string())],
            "unknown",
        ),
        (
            "gh-config-dir",
            vec![
                ("HOME", empty_home.display().to_string()),
                ("GH_CONFIG_DIR", gh_cfg.display().to_string()),
            ],
            "unknown",
        ),
        (
            "xdg-config-home",
            vec![
                ("HOME", empty_home.display().to_string()),
                ("XDG_CONFIG_HOME", xdg_cfg.display().to_string()),
            ],
            "unknown",
        ),
        (
            "no-hosts-real-gh",
            vec![("HOME", empty_home.display().to_string())],
            "no",
        ),
    ];

    let watch_list: Vec<String> = planted_all
        .iter()
        .map(|p| p.display().to_string())
        .collect();
    for (label, extra_env, expected_gh_auth) in cases {
        let out_file = sandbox.0.join(format!("r2-{label}.json"));
        let mut env_map = serde_json::Map::new();
        env_map.insert("PATH".into(), json!(path_env.to_string_lossy()));
        env_map.insert(
            "OPENWIZ_MARKET_R2_OUT".into(),
            json!(out_file.display().to_string()),
        );
        for (k, v) in extra_env {
            env_map.insert(k.into(), json!(v));
        }
        let payload = json!({
            "watch": watch_list,
            "cmd": [
                exe.display().to_string(),
                "--exact",
                "market::market_search_real_system_probe_never_opens_planted_token_files",
                "--nocapture"
            ],
            "env": env_map,
        })
        .to_string();
        let output = Command::new("python3")
            .args(["-I", "-c", watch_script, &payload])
            .stdin(Stdio::null())
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "inotify wrapper failed on {label}: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let result: Value = serde_json::from_slice(&output.stdout).unwrap();
        assert_eq!(result["rc"], 0, "child failed on {label}: {result}");
        assert_eq!(
            result["opened"],
            json!([]),
            "planted credential file was opened during {label}: {result}"
        );
        let doc_bytes = fs::read_to_string(&out_file).unwrap();
        assert!(!doc_bytes.contains("SYNTHETIC_PLANTED_TOKEN"));
        let doc: Value = serde_json::from_str(&doc_bytes).unwrap();
        let gh_hit = doc["hits"]
            .as_array()
            .unwrap()
            .iter()
            .find(|h| h["local_fit"]["github_backed"] == true)
            .unwrap();
        assert_eq!(
            gh_hit["local_fit"]["github_signed_in"], expected_gh_auth,
            "case {label}"
        );
    }

    let src = fs::read_to_string(Path::new(ROOT).join("crates/cli/src/market.rs")).unwrap();
    for forbidden in [
        "File::open",
        "fs::read",
        "OpenOptions",
        ".netrc",
        ".git-credentials",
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

#[test]
fn market_install_requires_one_id_and_explicit_consent() {
    let catches =
        "catches: ambiguous flags or a second id reaching a write through search dispatch";
    for argv in [
        &["install", "demo"][..],
        &["install", "demo", "--yes"],
        &["install", "--yes", "demo"],
    ] {
        assert!(market::parse(&os_args(argv)).is_ok(), "{catches}: {argv:?}");
    }
    for argv in [
        &["install"][..],
        &["install", ""],
        &["install", "../demo"],
        &["install", "demo", "other"],
        &["install", "demo", "--yes", "--yes"],
        &["install", "demo", "--json"],
    ] {
        assert!(
            market::parse(&os_args(argv)).is_err(),
            "{catches}: {argv:?}"
        );
    }
}

#[test]
fn market_install_selected_build() {
    let catches = "catches: preview writes, missing or substituted pins, duplicate selections, receipt loss and unconfirmed driver installs";
    let source = "1".repeat(40);
    let pin = "2".repeat(40);
    let snapshot = "3".repeat(40);
    let skill = "runtime/skills/demo/SKILL.md";
    let script = "runtime/drivers/fetch.py";
    let Some(root) = std::env::var_os("SYN_MARKET_ROOT") else {
        let sandbox = Sandbox::new();
        let root = sandbox
            .0
            .canonicalize()
            .unwrap()
            .join("install with ' spaces");
        let build = root.join("state/service/builds").join(&source);
        fs::create_dir_all(&build).unwrap();
        for path in [&root, &root.join("state"), &build] {
            fs::set_permissions(path, fs::Permissions::from_mode(0o700)).unwrap();
        }
        std::os::unix::fs::symlink(&build, root.join("current")).unwrap();
        let exe = build.join("openwiz");
        place::place(&std::env::current_exe().unwrap(), &exe);
        let output = Command::new(exe)
            .env_clear()
            .env("SYN_MARKET_ROOT", &root)
            .env("HOME", root.join("home"))
            .arg("--exact")
            .arg("market::market_install_selected_build")
            .stdin(Stdio::null())
            .output()
            .unwrap();
        assert!(
            output.status.success() && String::from_utf8_lossy(&output.stdout).contains("1 passed"),
            "{catches}: {} {}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        );
        return;
    };
    let root = Path::new(&root);
    let build = root.join("current").canonicalize().unwrap();
    let dest = root.join("home/.codex/skills/demo");
    let log = root.join("state/market/installs.jsonl");
    fs::create_dir_all(root.join("home/.codex")).unwrap();
    let fake = r#"#!/not/an/interpreter
import sys, json, pathlib, os, signal
root = pathlib.Path(sys.argv[4])
(root/'calls').write_text(json.dumps(sys.argv))
assert sys.flags.isolated
mode = (root/'answer').read_text()
if mode == 'signal': os.kill(os.getpid(), signal.SIGTERM)
if mode == 'error': print('{"error":"refused"}')
elif mode != 'yes': sys.exit(1)
else: print(json.dumps(dict(name='relay',version='1.0.0',publisher='synthetic',repository='synthetic/relay',sha256='a'*64)))
"#;
    let mut assets = vec![];
    for (path, data) in [
        ("runtime/openwiz-build.txt", "test".to_string()),
        (
            "runtime/wizskills.lock",
            json!({"version":"0.5.1","commit":pin,"tree":snapshot}).to_string(),
        ),
        (skill, "# Synthetic".into()),
        ("runtime/skills/demo/scripts/run.sh", "#!/bin/sh\n".into()),
        (script, fake.into()),
    ] {
        let file = build.join(path);
        fs::create_dir_all(file.parent().unwrap()).unwrap();
        fs::write(&file, &data).unwrap();
        let mode = if path.ends_with(".sh") { 0o700 } else { 0o600 };
        fs::set_permissions(&file, fs::Permissions::from_mode(mode)).unwrap();
        assets.push(json!({"path":path,"mode":format!("{mode:04o}"),"bytes":data.len(),"sha256":openwiz_core::messaging::sha256_hex(data.as_bytes())}));
    }
    fs::write(
        build.join("install-manifest.json"),
        json!({"schema":"openwiz.install.v1","source":source,"assets":assets}).to_string(),
    )
    .unwrap();
    let mut index = load_fixture("registry.json");
    index["commit"] = json!(snapshot);
    let item = &mut index["listings"][1];
    item["id"] = json!("wizskills-demo");
    item["proof"] = json!({"skill":{"source":format!("openwizdev/WizSkills@{pin}")}});
    let driver = &mut index["listings"][2];
    driver["publisher"] = json!("synthetic");
    driver["package"] = json!({"driver":"relay","version":"1.0.0","commit":pin,"sha256":"a".repeat(64),"kit_commit":source,"repository":"synthetic/relay","asset_url":"https://github.com/synthetic/relay/releases/download/v1.0.0/driver.tar.gz"});
    driver["proof"] =
        json!({"receipt":{"path":"receipts/syn-review-driver/2026-01-01-222222222222.txt"}});
    let run = |data: &str, id: &str, yes: bool, expected: i32| {
        let src = FakeSource::ok(data);
        let mut args = os_args(&["install", id]);
        if yes {
            args.push("--yes".into());
        }
        let (mut out, mut err) = (vec![], vec![]);
        let rc = market::run_with(&args, &src, &SystemProbe, &mut out, &mut err);
        if rc != 0 {
            assert!(out.is_empty(), "failure leaked a success card");
        }
        let text = String::from_utf8([out, err].concat()).unwrap();
        assert_eq!(rc, expected, "{catches}: {text}");
        assert_eq!(src.calls.load(Ordering::Relaxed), 1);
        text
    };
    let full = index.to_string();
    let id = "wizskills-demo";
    let mut failures = Vec::new();
    let mut check_local = |listing: &str, reason: &str| {
        for yes in [false, true] {
            let mut args = os_args(&["install", listing]);
            if yes {
                args.insert(1, "--yes".into());
            }
            let (mut out, mut err) = (vec![], vec![]);
            let rc = market::run_with(
                &args,
                &FakeSource::ok(&full),
                &SystemProbe,
                &mut out,
                &mut err,
            );
            let error = String::from_utf8(err).unwrap();
            if rc != 1 || !out.is_empty() || error != format!("openwiz: market install: {reason}\n")
            {
                failures.push(format!(
                    "{reason}, yes={yes}: exit {rc}, {error}{}",
                    String::from_utf8_lossy(&out)
                        .lines()
                        .last()
                        .unwrap_or_default()
                ));
            }
            assert!(!log.parent().unwrap().exists() && !dest.parent().unwrap().exists());
            assert!(!root.join("skills").exists() && !root.join("calls").exists());
        }
    };
    let manifest = build.join("install-manifest.json");
    let saved = build.join("manifest.saved");
    fs::rename(&manifest, &saved).unwrap();
    check_local(id, "run the installed build");
    fs::rename(&saved, &manifest).unwrap();
    fs::remove_file(root.join("current")).unwrap();
    check_local(id, "no matching selected build");
    let refusal = "listed only: no verified package yet";
    for data in [
        full.replace("available", "being-built"),
        full.replace(&pin, ""),
        full.replace(&pin, &"2".repeat(39)),
        full.replace("openwizdev/WizSkills@", "synthetic/WizSkills@"),
    ] {
        assert!(run(&data, id, false, 0).contains(refusal));
        assert!(run(&data, id, true, 1).contains(refusal));
    }
    std::os::unix::fs::symlink(&build, root.join("current")).unwrap();
    let harness = root.join("home/.codex");
    fs::remove_dir(&harness).unwrap();
    check_local(id, "no agent directory found for installing skills");
    let other = root.join("other");
    fs::create_dir(&other).unwrap();
    std::os::unix::fs::symlink(&other, &harness).unwrap();
    check_local(
        id,
        "agent directory must be a real directory without symlinks",
    );
    assert_eq!(fs::read_dir(&other).unwrap().count(), 0);
    fs::remove_file(&harness).unwrap();
    fs::create_dir(&harness).unwrap();
    let installed = root.join("drivers/relay");
    fs::create_dir_all(&installed).unwrap();
    let approval = installed.join("approval.json");
    let old_driver = json!({"publisher":"synthetic","repository":"synthetic/relay","version":"0.9.0","sha256":"a".repeat(64)}).to_string();
    fs::write(&approval, &old_driver).unwrap();
    check_local(
        "syn-review-driver",
        "installed driver differs from the verified package",
    );
    assert_eq!(fs::read_to_string(&approval).unwrap(), old_driver);
    fs::write(&approval, "{").unwrap();
    check_local("syn-review-driver", "invalid package metadata");
    assert_eq!(fs::read_to_string(&approval).unwrap(), "{");
    fs::write(&approval, old_driver.replace("0.9.0", "1.0.0")).unwrap();
    let repaired = fs::read(&approval).unwrap();
    assert!(run(&full, "syn-review-driver", false, 0).contains("drivers/relay/approval.json"));
    assert_eq!(fs::read(&approval).unwrap(), repaired);
    assert!(!log.exists() && !root.join("calls").exists());
    fs::remove_file(&approval).unwrap();
    fs::remove_dir(&installed).unwrap();
    assert!(failures.is_empty(), "{}", failures.join("\n"));
    let card = run(&full, id, false, 0);
    for label in [
        "Repositories",
        "Secrets",
        "Network",
        "Money",
        "Cost",
        "verified",
        "scripts/run.sh",
        ".openwiz-skill",
        "installs.jsonl",
    ] {
        assert!(card.contains(label), "{card}");
    }
    assert!(!dest.parent().unwrap().exists() && !log.parent().unwrap().exists());
    assert!(run(&full, "review", true, 1).contains("listed only: no verified package yet"));
    run(&full[..full.len() - 1], id, true, 1);
    let mut dup = index.clone();
    dup["listings"]
        .as_array_mut()
        .unwrap()
        .push(index["listings"][1].clone());
    run(&dup.to_string(), id, true, 1);
    for yes in [false, true] {
        assert!(
            run(&full.replace(&pin, &"4".repeat(40)), id, yes, 1).contains(
                "the market lists a different version of this skill than this OpenWiz build carries"
            )
        );
    }
    run(
        &full.replace("openwizdev/WizSkills@", "synthetic/WizSkills@"),
        id,
        true,
        1,
    );
    let mut wrong = index.clone();
    wrong["listings"][1]["category"] = json!("tool");
    run(&wrong.to_string(), id, true, 1);
    let extra = build.join("runtime/skills/demo/extra");
    fs::write(&extra, "extra").unwrap();
    run(&full, id, true, 1);
    fs::remove_file(extra).unwrap();
    fs::write(build.join(skill), "changed").unwrap();
    run(&full, id, true, 1);
    fs::write(build.join(skill), "# Synthetic").unwrap();
    assert!(!log.exists() && !dest.exists());
    fs::create_dir_all(log.parent().unwrap()).unwrap();
    let old =
        format!("{{\"id\":\"other\",\"version\":\"1.0.0\",\"time\":1,\"ref\":\"{source}\"}}\n");
    fs::write(&log, &old).unwrap();
    fs::create_dir_all(&dest).unwrap();
    fs::write(dest.join("mine"), "keep").unwrap();
    run(&full, id, true, 1);
    assert_eq!(fs::read_to_string(dest.join("mine")).unwrap(), "keep");
    fs::rename(&dest, dest.with_file_name("other")).unwrap();
    fs::write(&log, format!("{old}{{")).unwrap();
    run(&full, id, true, 1);
    assert!(!dest.exists());
    fs::write(&log, &old).unwrap();
    std::os::unix::fs::symlink(dest.with_file_name("other"), &dest).unwrap();
    run(&full, id, true, 1);
    fs::remove_file(&dest).unwrap();
    let stage = root
        .join("skills")
        .join(format!(".market-{}", std::process::id()));
    fs::create_dir_all(&stage).unwrap();
    run(&full, id, true, 1);
    assert!(dest.join("SKILL.md").exists() && stage.exists());
    assert_eq!(fs::read_to_string(&log).unwrap(), old);
    fs::remove_dir(stage).unwrap();
    run(&full, id, true, 0);
    assert_eq!(
        fs::read_to_string(dest.join("SKILL.md")).unwrap(),
        "# Synthetic"
    );
    assert_eq!(
        fs::read_to_string(dest.join(".openwiz-skill")).unwrap(),
        format!("openwiz.skill-copy.v1\n{source}\n")
    );
    assert_eq!(
        fs::read_to_string(dest.with_file_name("other").join("mine")).unwrap(),
        "keep"
    );
    let first = fs::read_to_string(&log).unwrap();
    assert!(first.starts_with(&old));
    let row: Value = serde_json::from_str(first.strip_prefix(&old).unwrap()).unwrap();
    assert_eq!(row["ref"], pin);
    assert_eq!(row["version"], "0.5.1");
    let driver = "syn-review-driver";
    assert!(run(&full, driver, false, 0).contains("drivers/relay/approval.json"));
    assert!(!root.join("calls").exists());
    let mut collision = index.clone();
    collision["listings"][0]["package"] = index["listings"][2]["package"].clone();
    run(&collision.to_string(), driver, true, 1);
    fs::write(build.join(script), "raise SystemExit(0)").unwrap();
    run(&full, driver, true, 1);
    fs::write(build.join(script), fake).unwrap();
    assert!(!root.join("calls").exists());
    for answer in ["no", "signal", "error", "yes"] {
        fs::write(root.join("answer"), answer).unwrap();
        run(&full, driver, true, if answer == "yes" { 0 } else { 1 });
        if answer != "yes" {
            assert_eq!(fs::read_to_string(&log).unwrap(), first);
        }
    }
    let args: Value = serde_json::from_slice(&fs::read(root.join("calls")).unwrap()).unwrap();
    assert_eq!(
        args,
        json!([
            build.join(script),
            "add",
            "relay",
            "--root",
            root,
            "--build",
            build,
            "--market-commit",
            snapshot
        ])
    );
    let last = fs::read_to_string(log).unwrap();
    let row: Value = serde_json::from_str(last.strip_prefix(&first).unwrap()).unwrap();
    assert_eq!(row["id"], driver);
    assert_eq!(row["ref"], pin);
    assert!(row["time"].is_u64());
}
