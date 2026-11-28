use super::{ROOT, Sandbox, discovered, fixture_cli};
use serde_json::{Value, json};
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

fn fixture(path: &str) -> Value {
    serde_json::from_slice(
        &fs::read(Path::new(ROOT).join("contracts/fixtures").join(path)).unwrap(),
    )
    .unwrap()
}

fn git_path() -> PathBuf {
    for dir in ["/usr/bin", "/bin", "/usr/local/bin"] {
        let candidate = Path::new(dir).join("git");
        if candidate.is_file() {
            return candidate;
        }
    }
    PathBuf::from("git")
}

fn run_git(dir: &Path, args: &[&str]) -> Output {
    let out = Command::new(git_path())
        .current_dir(dir)
        .env_clear()
        .env("PATH", "/usr/bin:/bin:/usr/local/bin")
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .env("GIT_AUTHOR_NAME", "Synthetic Owner")
        .env("GIT_AUTHOR_EMAIL", "synthetic@users.noreply.github.com")
        .env("GIT_COMMITTER_NAME", "Synthetic Owner")
        .env("GIT_COMMITTER_EMAIL", "synthetic@users.noreply.github.com")
        .args(args)
        .output()
        .unwrap();
    assert!(
        out.status.success(),
        "git {args:?} failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    out
}

fn git_stdout(dir: &Path, args: &[&str]) -> String {
    String::from_utf8(run_git(dir, args).stdout).unwrap()
}

fn git_home(initial: Option<&Value>) -> (Sandbox, Sandbox) {
    let home = Sandbox::new();
    let remote = Sandbox::new();
    run_git(&remote.0, &["init", "--bare", "-q"]);
    run_git(&home.0, &["init", "-q", "-b", "main"]);
    run_git(
        &home.0,
        &["remote", "add", "origin", remote.0.to_str().unwrap()],
    );
    fs::write(home.0.join("README.md"), b"synthetic home\n").unwrap();
    run_git(&home.0, &["add", "README.md"]);
    run_git(&home.0, &["commit", "-q", "-m", "Initial synthetic home"]);
    run_git(&home.0, &["push", "-q", "origin", "main"]);
    fs::write(home.0.join("notes.txt"), b"untracked owner note\n").unwrap();
    if let Some(doc) = initial {
        fs::create_dir_all(home.0.join(".openwiz")).unwrap();
        fs::write(
            home.0.join(".openwiz/settings.json"),
            serde_json::to_vec_pretty(doc).unwrap(),
        )
        .unwrap();
    }
    let catalogue = home.0.join("docs/agents");
    fs::create_dir_all(&catalogue).unwrap();
    fs::write(
        catalogue.join("models-offered.json"),
        serde_json::to_vec(&fixture("models/list/models-offered.json")).unwrap(),
    )
    .unwrap();
    for name in ["local", "boat", "cloudroom"] {
        let adapter = home.0.join("drivers").join(name);
        fs::create_dir_all(&adapter).unwrap();
        fs::write(adapter.join("driver"), b"fixture only\n").unwrap();
        fs::set_permissions(adapter.join("driver"), fs::Permissions::from_mode(0o700)).unwrap();
        fs::write(adapter.join("schema.json"), b"{}").unwrap();
    }
    (home, remote)
}

fn run_cli(home: &Sandbox, args: &[&str], extra_path: Option<&Path>) -> Output {
    let path = match extra_path {
        Some(dir) => format!("{}:/usr/bin:/bin", dir.display()),
        None => format!("{}:/usr/bin:/bin", home.0.join("bin").display()),
    };
    Command::new(fixture_cli())
        .current_dir(&home.0)
        .env_clear()
        .env("HOME", home.0.join("home"))
        .env("PATH", path)
        .env("OPENWIZ_ADAPTERS", home.0.join("drivers"))
        .args(args)
        .output()
        .unwrap()
}

fn schema_answer(output: &Output, exit: i32) -> Value {
    assert_eq!(
        output.status.code(),
        Some(exit),
        "stdout={} stderr={}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    let result: Value = serde_json::from_slice(&output.stdout).unwrap();
    let name = if matches!(exit, 1 | 2) {
        "cli.v1.schema.json"
    } else {
        "settings-cli.v1.schema.json"
    };
    let schema: Value =
        serde_json::from_slice(&fs::read(Path::new(ROOT).join("contracts").join(name)).unwrap())
            .unwrap();
    assert_eq!(
        super::schema::validate(&schema, &result),
        Vec::<String>::new()
    );
    result
}

#[test]
fn settings_set_commits_only_settings_file_on_backup_branch_without_pushing() {
    let first = fixture("settings/valid/new-file-nothing-signed-in.json");
    let (home, remote) = git_home(Some(&first));
    let main_before = git_stdout(&home.0, &["rev-parse", "main"]);

    let out1 = run_cli(
        &home,
        &[
            "settings",
            "set",
            "telemetry",
            "true",
            "--by",
            "Wiz chat",
            "--json",
        ],
        None,
    );
    assert_eq!(schema_answer(&out1, 0)["version"], 2);
    let bytes_v2 = fs::read(home.0.join(".openwiz/settings.json")).unwrap();

    let out2 = run_cli(
        &home,
        &[
            "settings",
            "set",
            "channels.slack",
            "true",
            "--by",
            "settings tab",
            "--json",
        ],
        None,
    );
    assert_eq!(schema_answer(&out2, 0)["version"], 3);
    let bytes_v3 = fs::read(home.0.join(".openwiz/settings.json")).unwrap();

    let log = git_stdout(&home.0, &["log", "--format=%s", "openwiz/settings"]);
    let subjects: Vec<_> = log.lines().collect();
    assert_eq!(
        subjects,
        vec!["settings v3: channels.slack", "settings v2: telemetry"]
    );
    let tree_files = git_stdout(
        &home.0,
        &["ls-tree", "-r", "--name-only", "openwiz/settings"],
    );
    assert_eq!(tree_files, ".openwiz/settings.json\n");
    let parent_files = git_stdout(
        &home.0,
        &["ls-tree", "-r", "--name-only", "openwiz/settings~1"],
    );
    assert_eq!(parent_files, ".openwiz/settings.json\n");
    assert_eq!(
        run_git(
            &home.0,
            &["show", "openwiz/settings~1:.openwiz/settings.json"]
        )
        .stdout,
        bytes_v2
    );
    assert_eq!(
        run_git(
            &home.0,
            &["show", "openwiz/settings:.openwiz/settings.json"]
        )
        .stdout,
        bytes_v3
    );
    assert_eq!(git_stdout(&home.0, &["rev-parse", "main"]), main_before);
    assert_eq!(
        git_stdout(&home.0, &["symbolic-ref", "--short", "HEAD"]).trim(),
        "main"
    );
    assert_eq!(
        fs::read(home.0.join("README.md")).unwrap(),
        b"synthetic home\n"
    );
    assert_eq!(
        fs::read(home.0.join("notes.txt")).unwrap(),
        b"untracked owner note\n"
    );
    let remote_refs = git_stdout(&remote.0, &["for-each-ref", "--format=%(refname)"]);
    assert!(!remote_refs.contains("openwiz/settings"));
    let worktrees = git_stdout(&home.0, &["worktree", "list", "--porcelain"]);
    assert_eq!(
        worktrees
            .lines()
            .filter(|l| l.starts_with("worktree "))
            .count(),
        1
    );
}

#[test]
fn settings_restore_rebuilds_identical_file_and_requires_force_over_existing() {
    let first = fixture("settings/valid/new-file-nothing-signed-in.json");
    let (home, _remote) = git_home(Some(&first));
    let out = run_cli(
        &home,
        &[
            "settings",
            "set",
            "telemetry",
            "true",
            "--by",
            "Wiz chat",
            "--json",
        ],
        None,
    );
    assert_eq!(schema_answer(&out, 0)["version"], 2);
    let saved = fs::read(home.0.join(".openwiz/settings.json")).unwrap();

    fs::remove_dir_all(home.0.join(".openwiz")).unwrap();
    let restored = run_cli(&home, &["settings", "restore", "--json"], None);
    assert_eq!(
        schema_answer(&restored, 0),
        json!({"schema": "openwiz.settings-cli.v1", "kind": "restored", "version": 2})
    );
    assert_eq!(
        fs::read(home.0.join(".openwiz/settings.json")).unwrap(),
        saved
    );

    fs::write(home.0.join(".openwiz/settings.json"), b"{\"local\":true}\n").unwrap();
    let refused = run_cli(&home, &["settings", "restore", "--json"], None);
    let refused_json = schema_answer(&refused, 5);
    assert_eq!(refused_json["kind"], "refused");
    assert_eq!(
        fs::read(home.0.join(".openwiz/settings.json")).unwrap(),
        b"{\"local\":true}\n"
    );

    let forced = run_cli(&home, &["settings", "restore", "--force"], None);
    assert_eq!(forced.status.code(), Some(0));
    assert_eq!(forced.stdout, b"version 2\n");
    assert_eq!(
        fs::read(home.0.join(".openwiz/settings.json")).unwrap(),
        saved
    );

    let (empty_home, _r2) = git_home(None);
    let missing = run_cli(&empty_home, &["settings", "restore", "--json"], None);
    assert_eq!(
        schema_answer(&missing, 3),
        json!({"schema": "openwiz.settings-cli.v1", "kind": "missing"})
    );
    for bad in [
        &["settings", "restore", "--unknown"][..],
        &["settings", "restore", "--force", "--force"][..],
        &["settings", "restore", "--json", "--json"][..],
    ] {
        let out = run_cli(&home, bad, None);
        assert_eq!(out.status.code(), Some(2), "{bad:?}");
    }
}

#[test]
fn settings_backup_failure_keeps_existing_data_and_retries_safely() {
    let first = fixture("settings/valid/new-file-nothing-signed-in.json");
    let (home, _remote) = git_home(Some(&first));
    let before = fs::read(home.0.join(".openwiz/settings.json")).unwrap();
    let trap = home.0.join("trap-bin");
    fs::create_dir_all(&trap).unwrap();
    let fake_git = trap.join("git");
    fs::write(&fake_git, "#!/bin/sh\nexit 1\n").unwrap();
    fs::set_permissions(&fake_git, fs::Permissions::from_mode(0o700)).unwrap();

    let failed = run_cli(
        &home,
        &[
            "settings",
            "set",
            "telemetry",
            "true",
            "--by",
            "Wiz chat",
            "--json",
        ],
        Some(&trap),
    );
    assert_eq!(schema_answer(&failed, 1)["error"]["kind"], "read_failed");
    assert_eq!(
        fs::read(home.0.join(".openwiz/settings.json")).unwrap(),
        before
    );
    let refs = git_stdout(&home.0, &["for-each-ref", "--format=%(refname)"]);
    assert!(!refs.contains("openwiz/settings"));

    let retried = run_cli(
        &home,
        &[
            "settings",
            "set",
            "telemetry",
            "true",
            "--by",
            "Wiz chat",
            "--json",
        ],
        None,
    );
    assert_eq!(schema_answer(&retried, 0)["version"], 2);
    let subjects = git_stdout(&home.0, &["log", "--format=%s", "openwiz/settings"]);
    assert_eq!(subjects, "settings v2: telemetry\n");
}

#[test]
fn settings_restore_is_discoverable_and_documented() {
    let catalogue = discovered();
    let restore = catalogue["commands"]
        .as_array()
        .unwrap()
        .iter()
        .find(|c| c["name"] == "settings.restore")
        .expect("settings.restore in help --agent");
    assert_eq!(restore["flags"], json!(["--force", "--json"]));
    let cli_doc = fs::read_to_string(Path::new(ROOT).join("docs/cli.md")).unwrap();
    assert!(cli_doc.contains("openwiz settings restore"));
    assert!(cli_doc.contains("openwiz/settings"));
}
