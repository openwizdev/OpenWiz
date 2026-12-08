//! CW3 (#4896): skill trigger counts over 14 days from local session logs, skill names only.
//! All homes, projects, skills and logs are synthetic.
use std::fs;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use serde_json::{Value, json};

use super::Sandbox;
use super::context::{Home, MARKER, check, fixtures};

fn golden(name: &str) -> Value {
    let path = fixtures().join("reports").join(format!("{name}.json"));
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

fn report(home: &Home) -> Value {
    let out = home.run(&["context", "--json"]);
    assert_eq!(out.status.code(), Some(0), "{out:?}");
    assert!(out.stderr.is_empty(), "{out:?}");
    let report: Value = serde_json::from_slice(&out.stdout).unwrap();
    assert_eq!(check("report", &report), Vec::<String>::new());
    report
}

/// `(agent, skill, triggers)` for every skill item, in report order.
fn triggers(report: &Value) -> Vec<(String, String, Value)> {
    let mut out = Vec::new();
    for agent in report["agents"].as_array().unwrap() {
        for item in agent["items"].as_array().into_iter().flatten() {
            if item["kind"] == "skill" {
                out.push((
                    agent["agent"].as_str().unwrap().to_owned(),
                    item["name"].as_str().unwrap().to_owned(),
                    item["triggers"].clone(),
                ));
            }
        }
    }
    out
}

fn count(n: u64) -> Value {
    json!({"state": "count", "value": n})
}

fn unknown(reason: &str) -> Value {
    json!({"state": "unknown", "reason": reason})
}

fn codex_rollout(home: &Home, name: &str) -> PathBuf {
    let mut found = Vec::new();
    let mut stack = vec![home.home.join(".codex/sessions")];
    while let Some(dir) = stack.pop() {
        for entry in fs::read_dir(dir).unwrap() {
            let path = entry.unwrap().path();
            if path.is_dir() {
                stack.push(path);
            } else if path.to_string_lossy().contains(name) {
                found.push(path);
            }
        }
    }
    assert_eq!(found.len(), 1, "{name}");
    found.pop().unwrap()
}

// catches: counts left `not-read`, logs outside the 14 days or from another project counted,
// a Codex read of another project's skill counted, and an unparseable Claude Code log read as zero.
#[test]
fn cw3_golden_homes_match_the_golden_reports_trigger_counts() {
    for name in ["full", "moved"] {
        let home = Home::new(name);
        let report = report(&home);
        let golden = golden(name);
        assert_eq!(triggers(&report), triggers(&golden), "{name}");
        assert_eq!(report["agents"], golden["agents"], "{name}");
    }
    let full = triggers(&report(&Home::new("full")));
    let get = |agent: &str, skill: &str| {
        full.iter()
            .find(|(a, s, _)| a == agent && s == skill)
            .map(|(_, _, t)| t.clone())
            .unwrap()
    };
    // In the window, in this project: a Skill tool call plus a slash command.
    assert_eq!(get("claude-code", "grill"), count(2));
    // 20 days ago in this project, and yesterday in another project: neither counts.
    assert_eq!(get("claude-code", "release-notes"), count(0));
    // Codex read 30 days ago in this project, and yesterday from another project: neither counts.
    assert_eq!(get("codex", "sql-format"), count(0));
    assert_eq!(get("codex", "lint-fix"), count(1));
}

fn write(path: &Path, text: &str) {
    fs::create_dir_all(path.parent().unwrap()).unwrap();
    fs::write(path, text).unwrap();
}

fn skill(dir: &Path, name: &str) {
    write(
        &dir.join("SKILL.md"),
        &format!("---\nname: {name}\ndescription: Synthetic skill {name}.\n---\nBody\n"),
    );
}

fn ago(days: u64, hours: u64) -> String {
    let now = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_secs();
    openwiz_cli::context::utc(now - days * 86_400 - hours * 3_600)
}

struct Built {
    sandbox: Sandbox,
    home: PathBuf,
    proj: PathBuf,
}

impl Built {
    fn new() -> Self {
        let sandbox = Sandbox::new();
        let root = sandbox.0.canonicalize().unwrap();
        let home = root.join("home");
        let proj = home.join("proj");
        fs::create_dir_all(proj.join(".git")).unwrap();
        fs::create_dir_all(proj.join("sub")).unwrap();
        for name in ["alpha", "beta"] {
            skill(&home.join(".claude/skills").join(name), name);
        }
        skill(&home.join(".codex/skills/alpha"), "alpha");
        // A folder whose skill name differs from the folder name.
        skill(&home.join(".agents/skills/gamma-dir"), "gamma-named");
        Built {
            sandbox,
            home,
            proj,
        }
    }

    fn claude_log(&self, file: &str, lines: &[Value]) {
        let key: String = self
            .proj
            .to_str()
            .unwrap()
            .chars()
            .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
            .collect();
        let text: String = lines.iter().map(|l| format!("{l}\n")).collect();
        write(
            &self.home.join(".claude/projects").join(key).join(file),
            &text,
        );
    }

    fn codex_log(&self, file: &str, cwd: &Path, reads: &[(String, String)]) {
        let mut text = format!(
            "{}\n",
            json!({"timestamp": ago(1, 0), "type": "session_meta",
                   "payload": {"id": "synthetic", "cwd": cwd}})
        );
        for (when, path) in reads {
            let arguments = json!({"command": ["sed", "-n", "1,200p", path]}).to_string();
            text += &format!(
                "{}\n",
                json!({"timestamp": when, "type": "response_item",
                       "payload": {"type": "function_call", "name": "shell",
                                   "arguments": arguments, "call_id": "call_synthetic"}})
            );
        }
        write(
            &self.home.join(".codex/sessions/2026/12/01").join(file),
            &text,
        );
    }

    fn run(&self) -> Value {
        let out = std::process::Command::new(super::fixture_cli())
            .args(["context", "--json"])
            .env_clear()
            .env("PATH", self.sandbox.0.join("bin"))
            .env("HOME", &self.home)
            .env("OPENWIZ_STATE_DIR", self.sandbox.0.join("state"))
            .current_dir(self.proj.join("sub"))
            .stdin(std::process::Stdio::null())
            .output()
            .unwrap();
        assert_eq!(out.status.code(), Some(0), "{out:?}");
        let report: Value = serde_json::from_slice(&out.stdout).unwrap();
        assert_eq!(check("report", &report), Vec::<String>::new());
        report
    }
}

fn claude_skill_call(when: &str, cwd: &Path, skill: &str) -> Value {
    json!({"type": "assistant", "timestamp": when, "cwd": cwd,
           "message": {"role": "assistant", "content": [
               {"type": "tool_use", "id": "toolu_synthetic", "name": "Skill", "input": {"skill": skill}}]}})
}

// catches: an off-by-one window (13 days counts, 15 doesn't), a sub-folder cwd dropped, a skill
// path matched inside a longer path, and a Codex skill whose folder differs from its name missed.
#[test]
fn cw3_window_edges_sub_folders_and_codex_paths() {
    let b = Built::new();
    let other = b.home.join("proj-other");
    b.claude_log(
        "s1.jsonl",
        &[
            claude_skill_call(&ago(13, 23), &b.proj, "alpha"),
            claude_skill_call(&ago(14, 1), &b.proj, "alpha"),
            claude_skill_call(&ago(1, 0), &b.proj.join("sub"), "beta"),
            claude_skill_call(&ago(1, 0), &other, "beta"),
            claude_skill_call(&ago(1, 0), &b.proj, "not-listed"),
            json!({"type": "assistant", "cwd": b.proj, "message": {"content": [
                {"type": "tool_use", "name": "Skill", "input": {"skill": "alpha"}}]}}),
        ],
    );
    let alpha = b.home.join(".codex/skills/alpha/SKILL.md");
    let gamma = b.home.join(".agents/skills/gamma-dir/SKILL.md");
    let s = |p: &Path| p.to_str().unwrap().to_owned();
    b.codex_log(
        "rollout-2026-12-01T10-00-00-a.jsonl",
        &b.proj,
        &[
            (ago(1, 0), s(&alpha)),
            (ago(15, 0), s(&alpha)),
            (ago(1, 0), format!("/elsewhere{}", s(&alpha))),
            (ago(1, 0), format!("{}.bak", s(&alpha))),
            (ago(1, 0), s(&gamma)),
        ],
    );
    b.codex_log(
        "rollout-2026-12-01T11-00-00-b.jsonl",
        &other,
        &[(ago(1, 0), s(&gamma))],
    );
    assert_eq!(
        triggers(&b.run()),
        vec![
            ("claude-code".into(), "alpha".into(), count(1)),
            ("claude-code".into(), "beta".into(), count(1)),
            ("codex".into(), "alpha".into(), count(1)),
            ("codex".into(), "gamma-named".into(), count(1)),
        ]
    );
}

// catches: an unparseable or unreadable log counted as zero, an unparseable log of one agent
// spoiling the other agent's counts, a compressed in-window rollout skipped as if empty, and a
// failed read changing a file; fixing the log and rerunning gives the counts back.
#[test]
fn cw3_unparseable_and_unreadable_logs_give_unknown_never_zero() {
    let moved = triggers(&report(&Home::new("moved")));
    assert_eq!(
        moved,
        vec![(
            "claude-code".into(),
            "notes-helper".into(),
            unknown("unparseable-log")
        )]
    );

    let home = Home::new("full");
    let rollout = codex_rollout(&home, "20000000-0000-4000-8000-000000000001");
    let good = fs::read_to_string(&rollout).unwrap();
    fs::write(&rollout, format!("{good}{{this line is not JSON\n")).unwrap();
    let before = home.tree();
    let broken = triggers(&report(&home));
    assert_eq!(home.tree(), before, "a failed read wrote a file");
    for (agent, skill, t) in &broken {
        if agent == "codex" {
            assert_eq!(t, &unknown("unparseable-log"), "{skill}");
        }
    }
    assert!(broken.contains(&("claude-code".into(), "grill".into(), count(2))));

    // A rollout changed outside the window that fails to parse is skipped, as the contract says.
    let old = rollout.with_file_name("rollout-2026-10-01T10-00-00-old.jsonl");
    fs::write(&old, "{not JSON\n").unwrap();
    fs::File::options()
        .write(true)
        .open(&old)
        .unwrap()
        .set_modified(SystemTime::now() - Duration::from_secs(20 * 86_400))
        .unwrap();
    fs::write(&rollout, &good).unwrap();
    let retried = triggers(&report(&home));
    assert_eq!(retried, triggers(&golden("full")), "retry after the fix");

    // A compressed rollout changed inside the window can't be read here: unknown, not zero.
    let zst = rollout.with_file_name("rollout-2026-12-01T10-00-00-z.jsonl.zst");
    fs::write(&zst, [0x28, 0xb5, 0x2f, 0xfd]).unwrap();
    for (agent, skill, t) in triggers(&report(&home)) {
        if agent == "codex" {
            assert_eq!(t, unknown("unreadable"), "{skill}");
        }
    }
    fs::remove_file(&zst).unwrap();

    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let key = home
            .home
            .join(".claude/projects")
            .read_dir()
            .unwrap()
            .map(|e| e.unwrap().path())
            .find(|p| {
                p.join("10000000-0000-4000-8000-000000000001.jsonl")
                    .exists()
            })
            .unwrap();
        let log = key.join("10000000-0000-4000-8000-000000000001.jsonl");
        fs::set_permissions(&log, fs::Permissions::from_mode(0o000)).unwrap();
        if fs::read(&log).is_err() {
            for (agent, skill, t) in triggers(&report(&home)) {
                if agent == "claude-code" {
                    assert_eq!(t, unknown("unreadable"), "{skill}");
                }
            }
        }
        fs::set_permissions(&log, fs::Permissions::from_mode(0o644)).unwrap();
    }
}

// catches: any part of a log other than a skill name reaching the report, the human text,
// stderr or a file OpenWiz writes, while the marker-carrying logs are really read.
#[test]
fn cw3_planted_marker_appears_nowhere_openwiz_prints_or_writes() {
    let home = Home::new("full");
    let before = home.tree();
    let json = home.run(&["context", "--json"]);
    let text = home.run(&["context"]);
    let apply = home.run(&["context", "apply", "ctx-0123456789abcdef", "--yes"]);
    for out in [&json, &text, &apply] {
        assert!(!String::from_utf8_lossy(&out.stdout).contains(MARKER));
        assert!(!String::from_utf8_lossy(&out.stderr).contains(MARKER));
    }
    for (path, bytes) in home.tree() {
        if before.get(&path) != Some(&bytes) {
            assert!(
                !String::from_utf8_lossy(&bytes).contains(MARKER),
                "{} carries the marker",
                path.display()
            );
        }
    }
    // The skill call whose argument and output carry the marker is counted.
    let report: Value = serde_json::from_slice(&json.stdout).unwrap();
    assert!(triggers(&report).contains(&("claude-code".into(), "pdf-tools".into(), count(1))));
}
