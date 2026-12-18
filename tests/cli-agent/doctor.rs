use crate::{ROOT, dirs, discovered, fixture_cli, place, schema};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::fs;
use std::io::Write;
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::atomic::{AtomicU64, Ordering};

struct Env {
    root: PathBuf,
    bin: PathBuf,
    home: PathBuf,
    state: PathBuf,
    work: PathBuf,
}

impl Env {
    fn new() -> Self {
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let id = NEXT.fetch_add(1, Ordering::Relaxed);
        let root = std::env::temp_dir().join(format!("openwiz-doc-{}-{id}", std::process::id()));
        let (bin, home, state, work) = (
            root.join("bin"),
            root.join("home"),
            root.join("state"),
            root.join("work"),
        );
        for d in [&root, &bin, &home, &work] {
            dirs::private_dir(d).unwrap();
        }
        Self {
            root,
            bin,
            home,
            state,
            work,
        }
    }

    fn exec(&self, name: &str, script: &str) {
        place::place_script(&self.bin.join(name), script);
    }

    fn cmd(&self, args: &[&str]) -> Command {
        let mut c = Command::new(fixture_cli());
        c.args(args)
            .env_clear()
            .env("PATH", &self.bin)
            .env("HOME", &self.home)
            .env("OPENWIZ_STATE_DIR", &self.state)
            .current_dir(&self.work);
        c
    }

    fn run(&self, args: &[&str]) -> Output {
        self.cmd(args).stdin(Stdio::null()).output().unwrap()
    }

    fn run_piped(&self, args: &[&str], input: &[u8]) -> Output {
        let mut ch = self
            .cmd(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        // Child may exit before reading stdin (non-TTY preview); ignore BrokenPipe.
        let _ = ch.stdin.take().unwrap().write_all(input);
        ch.wait_with_output().unwrap()
    }

    fn run_pty(&self, args: &[&str], input: &str) -> i32 {
        let py = "import os,pty,select,subprocess,sys\nm,s=pty.openpty()\np=subprocess.Popen(sys.argv[2:],stdin=s,stdout=s,stderr=s,close_fds=True)\nos.close(s);os.write(m,sys.argv[1].encode())\nwhile True:\n r,_,_=select.select([m],[],[],0.2)\n if r:\n  try:\n   if not os.read(m,4096):break\n  except OSError:break\n elif p.poll() is not None:break\nos.close(m);sys.exit(p.wait())\n";
        let out = Command::new("/usr/bin/python3")
            .args(["-I", "-c", py, input])
            .arg(fixture_cli())
            .args(args)
            .env_clear()
            .env("PATH", &self.bin)
            .env("HOME", &self.home)
            .env("OPENWIZ_STATE_DIR", &self.state)
            .current_dir(&self.work)
            .output()
            .unwrap();
        out.status.code().unwrap_or(-1)
    }
}

impl Drop for Env {
    fn drop(&mut self) {
        fn rw(p: &Path) {
            let Ok(m) = fs::symlink_metadata(p) else {
                return;
            };
            if m.file_type().is_dir() {
                let _ = fs::set_permissions(p, fs::Permissions::from_mode(0o700));
                if let Ok(rd) = fs::read_dir(p) {
                    for e in rd.flatten() {
                        rw(&e.path());
                    }
                }
            } else if !m.file_type().is_symlink() {
                let _ = fs::set_permissions(p, fs::Permissions::from_mode(0o600));
            }
        }
        rw(&self.root);
        let _ = fs::remove_dir_all(&self.root);
    }
}

fn mode(p: &Path) -> u32 {
    fs::symlink_metadata(p).unwrap().permissions().mode() & 0o777
}

fn chmod(p: &Path, m: u32) {
    fs::set_permissions(p, fs::Permissions::from_mode(m)).unwrap();
}

fn load_contract(name: &str) -> Value {
    let p = Path::new(ROOT).join("contracts").join(name);
    serde_json::from_str(&fs::read_to_string(p).unwrap()).unwrap()
}

fn check_doc(bytes: &[u8]) -> Value {
    let doc = openwiz_core::json_once::parse(bytes, false).expect("catches: bad JSON or dup keys");
    let c = load_contract("doctor.v1.schema.json");
    let top: BTreeSet<&str> = doc
        .as_object()
        .unwrap()
        .keys()
        .map(String::as_str)
        .collect();
    assert_eq!(top, BTreeSet::from(["schema", "checks"]));
    assert_eq!(doc["schema"], c["properties"]["schema"]["const"]);
    let p = &c["properties"]["checks"]["items"]["properties"];
    let ids = p["id"]["enum"].as_array().unwrap();
    let states = p["state"]["enum"].as_array().unwrap();
    let details = p["detail"]["enum"].as_array().unwrap();
    let checks = doc["checks"].as_array().unwrap();
    assert!(!checks.is_empty());
    for row in checks {
        let ks: BTreeSet<&str> = row
            .as_object()
            .unwrap()
            .keys()
            .map(String::as_str)
            .collect();
        assert_eq!(ks, BTreeSet::from(["id", "state", "detail", "fix"]));
        assert!(
            ids.contains(&row["id"])
                && states.contains(&row["state"])
                && details.contains(&row["detail"])
        );
        if let Some(fix) = row["fix"].as_object() {
            let fk: BTreeSet<&str> = fix.keys().map(String::as_str).collect();
            assert_eq!(fk, BTreeSet::from(["kind", "command"]));
            let k = fix["kind"].as_str().unwrap();
            assert!(
                matches!(k, "auto" | "command" | "manual")
                    && !fix["command"].as_str().unwrap().is_empty()
            );
            if k == "auto" {
                assert!(matches!(
                    row["id"].as_str(),
                    Some("state-dir" | "state-files")
                ));
            }
        }
    }
    doc
}

fn check_err(bytes: &[u8], code: i32) {
    let doc = openwiz_core::json_once::parse(bytes, false).expect("catches: bad error JSON");
    let c = load_contract("cli.v1.schema.json");
    assert_eq!(schema::validate(&c, &doc), Vec::<String>::new());
    assert_eq!(doc["command"], "doctor");
    assert_eq!(doc["exit_code"], code);
}

fn assert_row(doc: &Value, id: &str, state: &str, detail: &str) -> Value {
    let row = doc["checks"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["id"] == id)
        .unwrap();
    assert_eq!(row["state"], state, "catches: wrong state for {id}: {row}");
    assert_eq!(
        row["detail"], detail,
        "catches: wrong detail for {id}: {row}"
    );
    row.clone()
}

#[test]
fn doctor_json_reports_all_nine_checks_and_never_opens_planted_token() {
    let env = Env::new();
    dirs::private_dir(&env.state).unwrap();
    let trap = env.state.join("planted-token");
    fs::write(&trap, "synthetic-unreadable-token").unwrap();
    chmod(&trap, 0o000);
    let secret = env.state.join("secret-token");
    fs::write(&secret, "SYNTHETIC_SECRET_NEVER_OPEN").unwrap();
    chmod(&secret, 0o600);
    fs::create_dir_all(env.home.join(".config/gh")).unwrap();
    let hosts = env.home.join(".config/gh/hosts.yml");
    fs::write(
        &hosts,
        "github.com:\n  oauth_token: SYNTHETIC_SECRET_NEVER_OPEN\n",
    )
    .unwrap();
    chmod(&hosts, 0o000);

    symlink(fixture_cli(), env.bin.join("openwiz")).unwrap();
    for tool in ["git", "gh", "claude"] {
        env.exec(tool, "#!/bin/sh\nexit 0\n");
    }
    fs::create_dir_all(env.work.join(".openwiz")).unwrap();
    let valid = Path::new(ROOT).join("contracts/fixtures/settings/valid/full.json");
    fs::write(
        env.work.join(".openwiz/settings.json"),
        fs::read(valid).unwrap(),
    )
    .unwrap();
    let skill = env.home.join(".claude/skills/install");
    fs::create_dir_all(&skill).unwrap();
    fs::write(skill.join("SKILL.md"), "# synthetic install skill\n").unwrap();

    let out = env.run(&["doctor", "--json"]);
    assert_eq!(
        out.status.code(),
        Some(0),
        "catches: healthy doctor --json failed"
    );
    assert!(out.stderr.is_empty());
    let doc = check_doc(&out.stdout);
    let ids: Vec<&str> = doc["checks"]
        .as_array()
        .unwrap()
        .iter()
        .map(|c| c["id"].as_str().unwrap())
        .collect();
    let want = [
        "path",
        "state-dir",
        "state-files",
        "git",
        "gh",
        "gh-login",
        "agents",
        "settings",
        "skills",
    ];
    assert_eq!(ids, want, "catches: doctor dropped or reordered checks");
    for id in want {
        assert!(assert_row(&doc, id, "ok", "Check passed")["fix"].is_null());
    }
    let text = String::from_utf8_lossy(&out.stdout);
    assert!(
        !text.contains("SYNTHETIC_SECRET_NEVER_OPEN"),
        "catches: planted token leaked"
    );
    assert!(
        !env.state.join("doctor").exists(),
        "catches: plain doctor wrote state"
    );

    let plain = env.run(&["doctor"]);
    assert_eq!(plain.status.code(), Some(0));
    let plain_out = String::from_utf8_lossy(&plain.stdout);
    assert!(plain_out.contains("gh-login") && !plain_out.contains("SYNTHETIC_SECRET_NEVER_OPEN"));
}

#[test]
fn doctor_fix_dry_run_yes_and_undo_on_0755_state_folder() {
    let env = Env::new();
    fs::create_dir(&env.state).unwrap();
    chmod(&env.state, 0o755);
    let note = env.state.join("note");
    fs::write(&note, "keep-me\n").unwrap();
    chmod(&note, 0o644);
    env.exec("gh", "#!/bin/sh\nexit 0\n");

    let dry = env.run(&["doctor", "--fix", "--dry-run", "--json"]);
    assert_eq!(
        dry.status.code(),
        Some(0),
        "catches: --fix --dry-run failed"
    );
    let dry_doc = check_doc(&dry.stdout);
    assert_row(&dry_doc, "state-dir", "warn", "Permissions too broad");
    assert_row(&dry_doc, "state-files", "fail", "Permissions too broad");
    assert_eq!(
        (mode(&env.state), mode(&note)),
        (0o755, 0o644),
        "catches: dry run changed modes"
    );
    assert!(
        !env.state.join("doctor").exists(),
        "catches: dry run wrote undo folder"
    );

    let app = env.run(&["doctor", "--fix", "--yes", "--json"]);
    assert_eq!(app.status.code(), Some(0), "catches: --fix --yes failed");
    let app_doc = check_doc(&app.stdout);
    assert_row(&app_doc, "state-dir", "ok", "Check passed");
    assert_row(&app_doc, "state-files", "ok", "Check passed");
    assert_eq!(
        (mode(&env.state), mode(&note)),
        (0o700, 0o600),
        "catches: --fix did not tighten"
    );
    assert_eq!(fs::read_to_string(&note).unwrap(), "keep-me\n");
    let fix_dir = env.state.join("doctor");
    assert_eq!(mode(&fix_dir), 0o700);
    let recs: Vec<PathBuf> = fs::read_dir(&fix_dir)
        .unwrap()
        .map(|e| e.unwrap().path())
        .filter(|p| {
            p.file_name()
                .and_then(|n| n.to_str())
                .is_some_and(|n| n.starts_with("fix-") && n.ends_with(".json"))
        })
        .collect();
    assert_eq!(recs.len(), 1, "catches: missing fix-<UTC>.json");
    assert_eq!(mode(&recs[0]), 0o600);

    let undo = env.run(&["doctor", "--undo", "--json"]);
    assert_eq!(undo.status.code(), Some(0), "catches: --undo failed");
    let un_doc = check_doc(&undo.stdout);
    assert_row(&un_doc, "state-dir", "warn", "Permissions too broad");
    assert_row(&un_doc, "state-files", "fail", "Permissions too broad");
    assert_eq!(
        (mode(&env.state), mode(&note)),
        (0o755, 0o644),
        "catches: --undo did not restore"
    );
    assert_eq!(fs::read_to_string(&note).unwrap(), "keep-me\n");

    let fresh = Env::new();
    let created = fresh.run(&["doctor", "--fix", "--yes", "--json"]);
    assert_eq!(created.status.code(), Some(0));
    assert_row(
        &check_doc(&created.stdout),
        "state-dir",
        "ok",
        "Check passed",
    );
    assert_eq!(
        mode(&fresh.state),
        0o700,
        "catches: missing state dir not created at 0700"
    );
}

#[test]
fn doctor_fix_confirmation_gate_piped_non_tty_and_real_pty() {
    let env = Env::new();
    fs::create_dir(&env.state).unwrap();
    chmod(&env.state, 0o755);

    let piped = env.run_piped(&["doctor", "--fix"], b"yes\n");
    assert_eq!(piped.status.code(), Some(0));
    assert_eq!(
        mode(&env.state),
        0o755,
        "catches: piped yes granted --fix authority"
    );
    assert!(!env.state.join("doctor").exists());

    for bad in ["YES\n", "y\n", "no\n"] {
        assert_eq!(env.run_pty(&["doctor", "--fix"], bad), 0);
        assert_eq!(
            mode(&env.state),
            0o755,
            "catches: non-exact TTY {bad:?} applied --fix"
        );
    }
    assert_eq!(env.run_pty(&["doctor", "--fix"], "yes\n"), 0);
    assert_eq!(
        mode(&env.state),
        0o700,
        "catches: exact TTY yes did not apply --fix"
    );
}

#[test]
fn doctor_checks_unknown_login_signed_out_invalid_settings_and_missing_items() {
    let env = Env::new();
    dirs::private_dir(&env.state).unwrap();
    env.exec("openwiz", "#!/bin/sh\nexit 0\n");
    env.exec("gh", "#!/bin/sh\nexit 2\n");
    fs::create_dir_all(env.work.join(".openwiz")).unwrap();
    fs::write(env.work.join(".openwiz/settings.json"), b"{bad").unwrap();

    let out = env.run(&["doctor", "--json"]);
    assert_eq!(out.status.code(), Some(0));
    let doc = check_doc(&out.stdout);
    assert_row(&doc, "path", "warn", "Different binary");
    assert_row(&doc, "git", "fail", "Missing");
    assert_row(&doc, "gh-login", "unknown", "Could not verify");
    assert_row(&doc, "agents", "warn", "Missing");
    assert_row(&doc, "settings", "fail", "Invalid settings");
    assert_row(&doc, "skills", "unknown", "Could not verify");

    let text = String::from_utf8_lossy(&env.run(&["doctor"]).stdout).into_owned();
    assert!(
        text.contains("unknown") && !text.to_ascii_lowercase().contains("signed in"),
        "catches: unknown login printed signed in: {text}"
    );

    env.exec("gh", "#!/bin/sh\nexit 1\n");
    let so = check_doc(&env.run(&["doctor", "--json"]).stdout);
    let row = assert_row(&so, "gh-login", "fail", "Signed out");
    assert_eq!(
        row["fix"],
        json!({"kind": "command", "command": "gh auth login"})
    );
}

#[test]
fn doctor_failure_paths_and_safe_retry_keep_existing_data() {
    let env = Env::new();
    let target = env.root.join("real-target");
    fs::create_dir(&target).unwrap();
    chmod(&target, 0o755);
    symlink(&target, &env.state).unwrap();
    let refused = env.run(&["doctor", "--fix", "--yes", "--json"]);
    assert_eq!(
        refused.status.code(),
        Some(5),
        "catches: symlink state dir was auto-fixed"
    );
    check_err(&refused.stdout, 5);
    assert_eq!(mode(&target), 0o755);

    let retry = Env::new();
    fs::create_dir(&retry.state).unwrap();
    chmod(&retry.state, 0o755);
    assert_eq!(
        retry.run(&["doctor", "--fix", "--yes"]).status.code(),
        Some(0)
    );
    let corrupt = retry.state.join("doctor/fix-20990101T000000.000000Z.json");
    fs::write(&corrupt, b"{truncated").unwrap();
    chmod(&corrupt, 0o600);
    let fail = retry.run(&["doctor", "--undo", "--json"]);
    assert_eq!(fail.status.code(), Some(1), "catches: corrupt undo ignored");
    check_err(&fail.stdout, 1);
    assert_eq!(mode(&retry.state), 0o700);
    fs::remove_file(&corrupt).unwrap();
    assert_eq!(
        retry.run(&["doctor", "--undo", "--json"]).status.code(),
        Some(0)
    );
    assert_eq!(
        mode(&retry.state),
        0o755,
        "catches: retry after corrupt undo failed"
    );

    let outside = retry.root.join("outside");
    fs::write(&outside, "x\n").unwrap();
    chmod(&outside, 0o644);
    let evil = retry.state.join("doctor/fix-20990202T000000.000000Z.json");
    let body = r#"{"schema":"openwiz.doctor-fix.v1","created_at":"2099-02-02T00:00:00.000000Z","created_state_dir":false,"entries":[{"path":"../outside","previous_mode":493,"applied_mode":384,"kind":"file"}]}"#;
    fs::write(&evil, body).unwrap();
    chmod(&evil, 0o600);
    let trav = retry.run(&["doctor", "--undo", "--json"]);
    assert_eq!(
        trav.status.code(),
        Some(5),
        "catches: undo allowed path traversal"
    );
    check_err(&trav.stdout, 5);
    assert_eq!(mode(&outside), 0o644);

    for bad in [
        vec!["doctor", "--undo", "--fix", "--json"],
        vec!["doctor", "--json", "--json"],
        vec!["doctor", "--unknown", "--json"],
        vec!["doctor", "--fix=true", "--json"],
        vec!["doctor", "extra", "--json"],
    ] {
        let out = retry.run(&bad);
        assert_eq!(
            out.status.code(),
            Some(2),
            "catches: invalid args accepted: {bad:?}"
        );
        check_err(&out.stdout, 2);
    }
}

#[test]
fn doctor_catalogue_and_cli_schema_discovery() {
    let cat = discovered();
    let row = cat["commands"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "doctor")
        .unwrap();
    assert_eq!(
        row["flags"],
        json!(["--fix", "--dry-run", "--undo", "--yes", "--json"])
    );
    assert_eq!(
        row["stdin"],
        json!("tty_confirm"),
        "catches: doctor tty_confirm missing"
    );
    assert_eq!(
        row["effects"],
        json!(["source_read", "state_read", "state_write"])
    );
    assert_eq!(row["sources"], json!(["gh"]));
    assert_eq!(row["json"], json!(true));
    let codes: Vec<i64> = row["exits"]
        .as_array()
        .unwrap()
        .iter()
        .map(|e| e["code"].as_i64().unwrap())
        .collect();
    assert_eq!(codes, [0, 1, 2, 5]);
    assert!(row["results"].as_array().unwrap().iter().any(|r| {
        r["schema"] == "openwiz.doctor.v1" && r["reference"] == "contracts/doctor.v1.schema.json#"
    }));
    let c = load_contract("cli.v1.schema.json");
    assert_eq!(
        schema::validate(&c, &cat),
        Vec::<String>::new(),
        "catches: cli schema rejects doctor"
    );
}
