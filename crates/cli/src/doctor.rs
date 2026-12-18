use std::ffi::OsString;
use std::fmt::Write as _;
use std::fs::{self, DirBuilder, OpenOptions};
use std::io::{self, BufRead, ErrorKind, IsTerminal, Read, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Component, Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

use serde::Serialize;
use serde_json::Value;

use crate::init::{LoginTool, login_status_process};
use crate::state::default_state_dir;
use crate::{EXIT_OK, EXIT_READ_FAILED, EXIT_USAGE, clean};

const SCHEMA: &str = "openwiz.doctor.v1";
const RECORD_SCHEMA: &str = "openwiz.doctor-fix.v1";
const DOCTOR_SUBDIR: &str = "doctor";
const AGENTS: &[&str] = &["claude", "codex", "opencode"];
const MAX_JSON_BYTES: u64 = 1024 * 1024;
const LOGIN_BUDGET: Duration = Duration::from_secs(6);
const PROMPT_MAX_BYTES: u64 = 256;
const EXIT_REFUSED: i32 = 5;

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Args {
    pub fix: bool,
    pub dry_run: bool,
    pub undo: bool,
    pub yes: bool,
    pub json: bool,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
enum CheckState {
    Ok,
    Warn,
    Fail,
    Unknown,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
enum FixKind {
    Auto,
    Command,
    Manual,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
struct Fix {
    kind: FixKind,
    command: String,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
struct Check {
    id: &'static str,
    state: CheckState,
    detail: &'static str,
    fix: Option<Fix>,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
struct Report {
    schema: &'static str,
    checks: Vec<Check>,
}

impl Check {
    fn ok(id: &'static str) -> Self {
        Self {
            id,
            state: CheckState::Ok,
            detail: "Check passed",
            fix: None,
        }
    }

    fn unknown(id: &'static str) -> Self {
        Self {
            id,
            state: CheckState::Unknown,
            detail: "Could not verify",
            fix: None,
        }
    }

    fn with_fix(
        id: &'static str,
        state: CheckState,
        detail: &'static str,
        kind: FixKind,
        command: &str,
    ) -> Self {
        Self {
            id,
            state,
            detail,
            fix: Some(Fix {
                kind,
                command: command.to_owned(),
            }),
        }
    }
}

enum FixError {
    Refused(&'static str),
    Failed(&'static str),
}

struct ChmodOp {
    rel_path: String,
    abs_path: PathBuf,
    previous_mode: u32,
    target_mode: u32,
    kind: &'static str,
}

struct FixPlan {
    state_dir: PathBuf,
    create_state_dir: bool,
    ops: Vec<ChmodOp>,
}

impl FixPlan {
    fn is_empty(&self) -> bool {
        !self.create_state_dir && self.ops.is_empty()
    }
}

#[derive(Serialize)]
struct FixEntryJson {
    path: String,
    previous_mode: u32,
    applied_mode: u32,
    kind: String,
}

#[derive(Serialize)]
struct FixRecordJson {
    schema: &'static str,
    created_at: String,
    created_state_dir: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    undone_at: Option<String>,
    entries: Vec<FixEntryJson>,
}

pub fn parse(args: &[OsString]) -> Result<Args, String> {
    let mut parsed = Args::default();
    for raw in args {
        let arg = raw
            .to_str()
            .ok_or_else(|| "an argument is not valid UTF-8".to_owned())?;
        if arg == "--" {
            return Err("doctor does not accept -- or positional arguments".to_owned());
        }
        if arg.starts_with("--") && arg.contains('=') {
            return Err(format!("option {} takes no value", clean(arg)));
        }
        match arg {
            "--fix" => set_once(&mut parsed.fix, "--fix")?,
            "--dry-run" => set_once(&mut parsed.dry_run, "--dry-run")?,
            "--undo" => set_once(&mut parsed.undo, "--undo")?,
            "--yes" => set_once(&mut parsed.yes, "--yes")?,
            "--json" => set_once(&mut parsed.json, "--json")?,
            other if other.starts_with('-') => {
                return Err(format!("unknown option {}", clean(other)));
            }
            other => return Err(format!("unexpected argument {}", clean(other))),
        }
    }
    if parsed.undo && (parsed.fix || parsed.dry_run || parsed.yes) {
        return Err("--undo cannot be combined with --fix, --dry-run or --yes".to_owned());
    }
    Ok(parsed)
}

fn set_once(slot: &mut bool, flag: &str) -> Result<(), String> {
    if *slot {
        return Err(format!("duplicate option {flag}"));
    }
    *slot = true;
    Ok(())
}

fn wants_json(args: &[OsString]) -> bool {
    for arg in args {
        let bytes = arg.as_encoded_bytes();
        if bytes == b"--" {
            break;
        }
        if bytes == b"--json" {
            return true;
        }
    }
    false
}

pub fn run(args: &[OsString], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    let parsed = match parse(args) {
        Ok(parsed) => parsed,
        Err(msg) => return emit_error(wants_json(args), EXIT_USAGE, "usage", &msg, stdout, stderr),
    };
    let state_dir = default_state_dir(&|k| std::env::var_os(k)).ok();
    let uid = current_uid();

    if parsed.undo {
        return match undo_last_fix(state_dir.as_deref(), uid) {
            Ok(n) => {
                let note = format!("Restored {n} state mode(s) from the last fix record.\n");
                write_report(&run_all(), parsed.json, Some(&note), stdout, stderr)
            }
            Err(err) => emit_fix_error(parsed.json, err, stdout, stderr),
        };
    }

    if parsed.fix {
        let plan = match plan_fixes(state_dir.as_deref(), uid) {
            Ok(plan) => plan,
            Err(err) => return emit_fix_error(parsed.json, err, stdout, stderr),
        };
        if plan.is_empty() {
            return write_report(
                &run_all(),
                parsed.json,
                Some("No auto fixes needed.\n"),
                stdout,
                stderr,
            );
        }
        if parsed.dry_run {
            let preview = format_plan("Dry run (no changes applied):", &plan);
            return write_preview_or_report(&run_all(), parsed.json, &preview, stdout, stderr);
        }
        let authorized = if parsed.yes {
            true
        } else if !io::stdin().is_terminal() {
            let preview = format_plan(
                "Preview only (non-interactive stdin; pass --yes or confirm on a terminal):",
                &plan,
            );
            return write_preview_or_report(&run_all(), parsed.json, &preview, stdout, stderr);
        } else {
            prompt_tty_yes(&plan, stderr)
        };
        if !authorized {
            let note = format_plan("Cancelled (no changes applied):", &plan);
            return write_preview_or_report(&run_all(), parsed.json, &note, stdout, stderr);
        }
        let Some(uid) = uid else {
            return emit_error(
                parsed.json,
                EXIT_REFUSED,
                "unavailable",
                "Current user cannot be verified.",
                stdout,
                stderr,
            );
        };
        return match apply_fixes(&plan, uid) {
            Ok(Some(path)) => {
                let name = path
                    .file_name()
                    .and_then(|n| n.to_str())
                    .unwrap_or("fix.json");
                let note = format!("Applied auto fixes. Undo record: doctor/{name}\n");
                write_report(&run_all(), parsed.json, Some(&note), stdout, stderr)
            }
            Ok(None) => write_report(
                &run_all(),
                parsed.json,
                Some("No auto fixes needed.\n"),
                stdout,
                stderr,
            ),
            Err(err) => emit_fix_error(parsed.json, err, stdout, stderr),
        };
    }

    write_report(&run_all(), parsed.json, None, stdout, stderr)
}

fn current_uid() -> Option<u32> {
    if !cfg!(any(target_os = "linux", target_os = "macos")) {
        return None;
    }
    let (reader, _writer) = io::pipe().ok()?;
    Some(rustix::fs::fstat(&reader).ok()?.st_uid)
}

fn nofollow_flag() -> i32 {
    rustix::fs::OFlags::NOFOLLOW.bits() as i32
}

fn run_all() -> Report {
    let state_dir = default_state_dir(&|k| std::env::var_os(k)).ok();
    let uid = current_uid();
    let gh_present = find_on_path("gh").is_some();
    Report {
        schema: SCHEMA,
        checks: vec![
            check_path(),
            check_state_dir(state_dir.as_deref(), uid),
            check_state_files(state_dir.as_deref(), uid),
            check_tool("git", "Install git"),
            if gh_present {
                Check::ok("gh")
            } else {
                Check::with_fix(
                    "gh",
                    CheckState::Fail,
                    "Missing",
                    FixKind::Manual,
                    "Install GitHub CLI (gh)",
                )
            },
            check_gh_login(gh_present),
            check_agents(),
            check_settings(),
            check_skills(),
        ],
    }
}

fn find_on_path(program: &str) -> Option<PathBuf> {
    let path = std::env::var_os("PATH")?;
    for dir in std::env::split_paths(&path) {
        if dir.as_os_str().is_empty() {
            continue;
        }
        let candidate = dir.join(program);
        if candidate.is_file()
            && rustix::fs::access(&candidate, rustix::fs::Access::EXEC_OK).is_ok()
        {
            return Some(candidate);
        }
    }
    None
}

fn same_executable(a: &Path, b: &Path) -> bool {
    if let (Ok(ca), Ok(cb)) = (fs::canonicalize(a), fs::canonicalize(b))
        && ca == cb
    {
        return true;
    }
    matches!((fs::metadata(a), fs::metadata(b)), (Ok(ma), Ok(mb)) if ma.dev() == mb.dev() && ma.ino() == mb.ino())
}

fn check_path() -> Check {
    let Ok(current) = std::env::current_exe() else {
        return Check::unknown("path");
    };
    let Some(found) = find_on_path("openwiz") else {
        return Check::with_fix(
            "path",
            CheckState::Warn,
            "Missing",
            FixKind::Manual,
            "export PATH=\"$HOME/.local/bin:$PATH\"",
        );
    };
    if same_executable(&current, &found) {
        Check::ok("path")
    } else {
        Check::with_fix(
            "path",
            CheckState::Warn,
            "Different binary",
            FixKind::Manual,
            "export PATH=\"$HOME/.local/bin:$PATH\"",
        )
    }
}

fn check_state_dir(state_dir: Option<&Path>, uid: Option<u32>) -> Check {
    let (Some(dir), Some(uid)) = (state_dir, uid) else {
        return Check::unknown("state-dir");
    };
    let meta = match fs::symlink_metadata(dir) {
        Ok(meta) => meta,
        Err(e) if e.kind() == ErrorKind::NotFound => {
            return Check::with_fix(
                "state-dir",
                CheckState::Warn,
                "Missing",
                FixKind::Auto,
                "openwiz doctor --fix",
            );
        }
        Err(_) => return Check::unknown("state-dir"),
    };
    if meta.file_type().is_symlink() || !meta.file_type().is_dir() {
        let detail = if meta.uid() != uid {
            "Wrong owner"
        } else {
            "Could not verify"
        };
        return Check::with_fix(
            "state-dir",
            CheckState::Fail,
            detail,
            FixKind::Manual,
            "Replace the OpenWiz state folder with an owned 0700 directory",
        );
    }
    if meta.uid() != uid {
        return Check::with_fix(
            "state-dir",
            CheckState::Fail,
            "Wrong owner",
            FixKind::Manual,
            "Fix ownership of the OpenWiz state folder",
        );
    }
    let mode = meta.mode() & 0o7777;
    if mode & 0o7077 != 0 {
        Check::with_fix(
            "state-dir",
            CheckState::Warn,
            "Permissions too broad",
            FixKind::Auto,
            "openwiz doctor --fix",
        )
    } else if mode != 0o700 {
        Check::with_fix(
            "state-dir",
            CheckState::Warn,
            "Could not verify",
            FixKind::Manual,
            "Set the OpenWiz state folder mode to 0700",
        )
    } else {
        Check::ok("state-dir")
    }
}

#[derive(Default)]
struct WalkFindings {
    wrong_owner: bool,
    too_broad: bool,
    unreadable: bool,
}

fn walk_state_metadata(dir: &Path, uid: u32, out: &mut WalkFindings) {
    let Ok(entries) = fs::read_dir(dir) else {
        out.unreadable = true;
        return;
    };
    for entry in entries {
        let Ok(entry) = entry else {
            out.unreadable = true;
            continue;
        };
        let path = entry.path();
        let Ok(meta) = fs::symlink_metadata(&path) else {
            out.unreadable = true;
            continue;
        };
        if meta.uid() != uid {
            out.wrong_owner = true;
        }
        let ft = meta.file_type();
        if ft.is_symlink() {
            continue;
        }
        let mode = meta.mode() & 0o7777;
        if ft.is_dir() {
            if mode & 0o7077 != 0 {
                out.too_broad = true;
            }
            walk_state_metadata(&path, uid, out);
        } else if ft.is_file() && mode & 0o7177 != 0 {
            out.too_broad = true;
        }
    }
}

fn check_state_files(state_dir: Option<&Path>, uid: Option<u32>) -> Check {
    let (Some(dir), Some(uid)) = (state_dir, uid) else {
        return Check::unknown("state-files");
    };
    let Ok(meta) = fs::symlink_metadata(dir) else {
        return Check::unknown("state-files");
    };
    if meta.file_type().is_symlink() || !meta.file_type().is_dir() || meta.uid() != uid {
        return Check::unknown("state-files");
    }
    let mut f = WalkFindings::default();
    walk_state_metadata(dir, uid, &mut f);
    if f.wrong_owner {
        Check::with_fix(
            "state-files",
            CheckState::Fail,
            "Wrong owner",
            FixKind::Manual,
            "Fix ownership of entries inside the OpenWiz state folder",
        )
    } else if f.too_broad {
        Check::with_fix(
            "state-files",
            CheckState::Fail,
            "Permissions too broad",
            FixKind::Auto,
            "openwiz doctor --fix",
        )
    } else if f.unreadable {
        Check::unknown("state-files")
    } else {
        Check::ok("state-files")
    }
}

fn check_tool(program: &'static str, hint: &str) -> Check {
    if find_on_path(program).is_some() {
        Check::ok(program)
    } else {
        Check::with_fix(program, CheckState::Fail, "Missing", FixKind::Manual, hint)
    }
}

fn check_gh_login(gh_present: bool) -> Check {
    if !gh_present {
        return Check::unknown("gh-login");
    }
    match login_status_process(LoginTool::Gh, Instant::now() + LOGIN_BUDGET).and_then(|s| s.code())
    {
        Some(0) => Check::ok("gh-login"),
        Some(1) => Check::with_fix(
            "gh-login",
            CheckState::Fail,
            "Signed out",
            FixKind::Command,
            "gh auth login",
        ),
        _ => Check::unknown("gh-login"),
    }
}

fn check_agents() -> Check {
    if AGENTS.iter().any(|a| find_on_path(a).is_some()) {
        Check::ok("agents")
    } else {
        Check::with_fix(
            "agents",
            CheckState::Warn,
            "Missing",
            FixKind::Manual,
            "Install an agent",
        )
    }
}

fn check_settings() -> Check {
    let path = Path::new(".openwiz/settings.json");
    let meta = match fs::symlink_metadata(path) {
        Ok(m) => m,
        Err(e) if e.kind() == ErrorKind::NotFound => return Check::ok("settings"),
        Err(_) => return Check::unknown("settings"),
    };
    if meta.file_type().is_symlink() || !meta.file_type().is_file() || meta.len() > MAX_JSON_BYTES {
        return Check::unknown("settings");
    }
    let Ok(file) = OpenOptions::new()
        .read(true)
        .custom_flags(nofollow_flag())
        .open(path)
    else {
        return Check::unknown("settings");
    };
    let mut bytes = Vec::new();
    if file
        .take(MAX_JSON_BYTES + 1)
        .read_to_end(&mut bytes)
        .is_err()
        || bytes.len() as u64 > MAX_JSON_BYTES
    {
        return Check::unknown("settings");
    }
    if crate::json_once::parse(&bytes, false)
        .ok()
        .is_some_and(|doc| openwiz_core::settings::read(&doc).is_ok())
    {
        Check::ok("settings")
    } else {
        Check::with_fix(
            "settings",
            CheckState::Fail,
            "Invalid settings",
            FixKind::Command,
            "openwiz settings show",
        )
    }
}

fn check_skills() -> Check {
    let home = std::env::var_os("HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .filter(|p| p.is_absolute());
    let codex_base = std::env::var_os("CODEX_HOME")
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .or_else(|| home.as_ref().map(|h| h.join(".codex")));
    let mut roots = Vec::new();
    if let Some(h) = &home {
        roots.push(h.join(".claude/skills"));
    }
    if let Some(c) = codex_base {
        roots.push(c.join("skills"));
    }
    if let Some(h) = &home {
        roots.extend([
            h.join(".cursor/skills"),
            h.join(".config/opencode/skills"),
            h.join(".grok/skills"),
        ]);
    }
    if roots
        .iter()
        .any(|r| fs::metadata(r.join("install/SKILL.md")).is_ok_and(|m| m.is_file()))
    {
        Check::ok("skills")
    } else {
        Check::unknown("skills")
    }
}

fn plan_fixes(state_dir: Option<&Path>, uid: Option<u32>) -> Result<FixPlan, FixError> {
    let (Some(state_dir), Some(uid)) = (state_dir, uid) else {
        return Err(FixError::Refused(
            "OpenWiz state folder or owner cannot be verified.",
        ));
    };
    let meta = match fs::symlink_metadata(state_dir) {
        Ok(m) => m,
        Err(e) if e.kind() == ErrorKind::NotFound => {
            return Ok(FixPlan {
                state_dir: state_dir.to_path_buf(),
                create_state_dir: true,
                ops: Vec::new(),
            });
        }
        Err(_) => return Err(FixError::Failed("Could not inspect OpenWiz state folder.")),
    };
    if meta.file_type().is_symlink() || !meta.file_type().is_dir() || meta.uid() != uid {
        return Err(FixError::Refused(
            "Refused: OpenWiz state folder is a symlink, not a directory, or owned by another user.",
        ));
    }
    let mut ops = Vec::new();
    collect_ops(state_dir, state_dir, uid, &mut ops)?;
    let root_mode = meta.mode() & 0o7777;
    if root_mode & 0o7077 != 0 {
        ops.push(ChmodOp {
            rel_path: ".".to_owned(),
            abs_path: state_dir.to_path_buf(),
            previous_mode: root_mode,
            target_mode: 0o700,
            kind: "dir",
        });
    }
    Ok(FixPlan {
        state_dir: state_dir.to_path_buf(),
        create_state_dir: false,
        ops,
    })
}

fn collect_ops(root: &Path, dir: &Path, uid: u32, ops: &mut Vec<ChmodOp>) -> Result<(), FixError> {
    let mut entries: Vec<PathBuf> = fs::read_dir(dir)
        .map_err(|_| FixError::Failed("Could not read OpenWiz state folder."))?
        .map(|e| {
            e.map(|e| e.path())
                .map_err(|_| FixError::Failed("Could not read OpenWiz state folder."))
        })
        .collect::<Result<Vec<_>, _>>()?;
    entries.sort();
    for path in entries {
        let meta = fs::symlink_metadata(&path)
            .map_err(|_| FixError::Failed("Could not inspect state folder entry."))?;
        if meta.uid() != uid || meta.file_type().is_symlink() {
            continue;
        }
        let rel = path
            .strip_prefix(root)
            .ok()
            .and_then(|p| p.to_str())
            .ok_or(FixError::Failed("Non-UTF-8 path inside state folder."))?
            .to_owned();
        let mode = meta.mode() & 0o7777;
        if meta.file_type().is_dir() {
            collect_ops(root, &path, uid, ops)?;
            if mode & 0o7077 != 0 {
                let target = if mode & 0o700 == 0 {
                    0o700
                } else {
                    mode & 0o700
                };
                ops.push(ChmodOp {
                    rel_path: rel,
                    abs_path: path,
                    previous_mode: mode,
                    target_mode: target,
                    kind: "dir",
                });
            }
        } else if meta.file_type().is_file() && mode & 0o7177 != 0 {
            ops.push(ChmodOp {
                rel_path: rel,
                abs_path: path,
                previous_mode: mode,
                target_mode: mode & 0o600,
                kind: "file",
            });
        }
    }
    Ok(())
}

fn apply_fixes(plan: &FixPlan, uid: u32) -> Result<Option<PathBuf>, FixError> {
    if plan.is_empty() {
        return Ok(None);
    }
    if plan.create_state_dir {
        DirBuilder::new()
            .recursive(true)
            .mode(0o700)
            .create(&plan.state_dir)
            .map_err(|_| FixError::Failed("Could not create OpenWiz state folder."))?;
        fs::set_permissions(&plan.state_dir, fs::Permissions::from_mode(0o700))
            .map_err(|_| FixError::Failed("Could not set permissions on OpenWiz state folder."))?;
    }
    verify_owned_dir(&plan.state_dir, uid)?;
    let doctor_dir = ensure_doctor_dir(&plan.state_dir, uid)?;
    let (rfc_utc, compact_utc) = now_utc();
    let (tmp_path, mut tmp_file) = create_temp_file(&doctor_dir)?;

    let mut applied: Vec<&ChmodOp> = Vec::new();
    for op in &plan.ops {
        if let Err(err) = apply_one_chmod(op, uid) {
            rollback_chmods(&applied);
            let _ = fs::remove_file(&tmp_path);
            return Err(err);
        }
        applied.push(op);
    }

    let record = FixRecordJson {
        schema: RECORD_SCHEMA,
        created_at: rfc_utc,
        created_state_dir: plan.create_state_dir,
        undone_at: None,
        entries: applied
            .iter()
            .map(|op| FixEntryJson {
                path: op.rel_path.clone(),
                previous_mode: op.previous_mode,
                applied_mode: op.target_mode,
                kind: op.kind.to_owned(),
            })
            .collect(),
    };
    let Ok(mut json) = serde_json::to_vec(&record) else {
        rollback_chmods(&applied);
        let _ = fs::remove_file(&tmp_path);
        return Err(FixError::Failed("Could not serialize doctor fix record."));
    };
    json.push(b'\n');

    let final_path = unique_record_path(&doctor_dir, &compact_utc);
    let write_res = tmp_file
        .write_all(&json)
        .and_then(|()| tmp_file.sync_all())
        .and_then(|()| {
            drop(tmp_file);
            fs::rename(&tmp_path, &final_path)
        });
    if write_res.is_err() {
        rollback_chmods(&applied);
        let _ = fs::remove_file(&tmp_path);
        return Err(FixError::Failed("Could not write doctor undo record."));
    }
    Ok(Some(final_path))
}

fn verify_owned_dir(path: &Path, uid: u32) -> Result<(), FixError> {
    let meta = fs::symlink_metadata(path)
        .map_err(|_| FixError::Failed("Could not inspect OpenWiz state folder."))?;
    if meta.file_type().is_symlink() || !meta.file_type().is_dir() || meta.uid() != uid {
        return Err(FixError::Refused(
            "Refused: OpenWiz state folder is a symlink, not a directory, or owned by another user.",
        ));
    }
    Ok(())
}

fn ensure_doctor_dir(state_dir: &Path, uid: u32) -> Result<PathBuf, FixError> {
    let dir = state_dir.join(DOCTOR_SUBDIR);
    match fs::symlink_metadata(&dir) {
        Ok(meta) => {
            if meta.file_type().is_symlink() || !meta.file_type().is_dir() || meta.uid() != uid {
                return Err(FixError::Refused(
                    "Refused: doctor state folder is a symlink or owned by another user.",
                ));
            }
            if (meta.mode() & 0o7777) & 0o7077 != 0 {
                fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))
                    .map_err(|_| FixError::Failed("Could not secure doctor state folder."))?;
            }
        }
        Err(e) if e.kind() == ErrorKind::NotFound => {
            DirBuilder::new()
                .mode(0o700)
                .create(&dir)
                .map_err(|_| FixError::Failed("Could not create doctor state folder."))?;
            fs::set_permissions(&dir, fs::Permissions::from_mode(0o700))
                .map_err(|_| FixError::Failed("Could not secure doctor state folder."))?;
        }
        Err(_) => return Err(FixError::Failed("Could not inspect doctor state folder.")),
    }
    Ok(dir)
}

fn create_temp_file(doctor_dir: &Path) -> Result<(PathBuf, fs::File), FixError> {
    static SEQ: AtomicU64 = AtomicU64::new(0);
    let pid = std::process::id();
    for _ in 0..32 {
        let seq = SEQ.fetch_add(1, Ordering::Relaxed);
        let path = doctor_dir.join(format!(".tmp-fix-{pid}-{seq}.json"));
        match OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .custom_flags(nofollow_flag())
            .open(&path)
        {
            Ok(file) => return Ok((path, file)),
            Err(e) if e.kind() == ErrorKind::AlreadyExists => continue,
            Err(_) => {
                return Err(FixError::Failed(
                    "Could not create temporary doctor undo record.",
                ));
            }
        }
    }
    Err(FixError::Failed(
        "Could not allocate temporary doctor undo record.",
    ))
}

fn unique_record_path(doctor_dir: &Path, compact_utc: &str) -> PathBuf {
    let base = doctor_dir.join(format!("fix-{compact_utc}.json"));
    if !base.exists() {
        return base;
    }
    for n in 1u32..1000 {
        let candidate = doctor_dir.join(format!("fix-{compact_utc}-{n}.json"));
        if !candidate.exists() {
            return candidate;
        }
    }
    base
}

fn apply_one_chmod(op: &ChmodOp, uid: u32) -> Result<(), FixError> {
    let meta = fs::symlink_metadata(&op.abs_path)
        .map_err(|_| FixError::Failed("State entry vanished before applying fix."))?;
    if meta.file_type().is_symlink() || meta.uid() != uid {
        return Err(FixError::Refused(
            "Refused: state entry changed to a symlink or another owner.",
        ));
    }
    let ok = match op.kind {
        "dir" => meta.file_type().is_dir(),
        "file" => meta.file_type().is_file(),
        _ => false,
    };
    if !ok {
        return Err(FixError::Refused("Refused: state entry changed file type."));
    }
    fs::set_permissions(&op.abs_path, fs::Permissions::from_mode(op.target_mode))
        .map_err(|_| FixError::Failed("Could not update permissions inside state folder."))
}

fn rollback_chmods(applied: &[&ChmodOp]) {
    for op in applied.iter().rev() {
        let _ = fs::set_permissions(&op.abs_path, fs::Permissions::from_mode(op.previous_mode));
    }
}

struct UndoEntry {
    rel_path: String,
    abs_path: PathBuf,
    previous_mode: u32,
    applied_mode: u32,
    kind: String,
}

fn undo_last_fix(state_dir: Option<&Path>, uid: Option<u32>) -> Result<usize, FixError> {
    let (Some(state_dir), Some(uid)) = (state_dir, uid) else {
        return Err(FixError::Refused(
            "OpenWiz state folder or owner cannot be verified.",
        ));
    };
    verify_owned_dir(state_dir, uid)?;
    let doctor_dir = state_dir.join(DOCTOR_SUBDIR);
    let dir_meta = match fs::symlink_metadata(&doctor_dir) {
        Ok(m) => m,
        Err(e) if e.kind() == ErrorKind::NotFound => {
            return Err(FixError::Refused("No doctor fix record available to undo."));
        }
        Err(_) => return Err(FixError::Failed("Could not inspect doctor undo folder.")),
    };
    if dir_meta.file_type().is_symlink() || !dir_meta.file_type().is_dir() || dir_meta.uid() != uid
    {
        return Err(FixError::Refused(
            "Refused: doctor undo folder is a symlink or owned by another user.",
        ));
    }
    let mut records: Vec<(String, PathBuf)> = Vec::new();
    for entry in fs::read_dir(&doctor_dir)
        .map_err(|_| FixError::Failed("Could not list doctor undo records."))?
    {
        let entry = entry.map_err(|_| FixError::Failed("Could not list doctor undo records."))?;
        if let Some(name) = entry.file_name().to_str()
            && name.starts_with("fix-")
            && name.ends_with(".json")
        {
            records.push((name.to_owned(), entry.path()));
        }
    }
    records.sort_by(|a, b| b.0.cmp(&a.0));

    for (_, path) in records {
        let meta = fs::symlink_metadata(&path)
            .map_err(|_| FixError::Failed("Could not inspect doctor undo record."))?;
        if meta.file_type().is_symlink() || !meta.file_type().is_file() || meta.uid() != uid {
            return Err(FixError::Refused(
                "Refused: doctor undo record is not an owned regular file.",
            ));
        }
        if meta.len() > MAX_JSON_BYTES {
            return Err(FixError::Failed("Doctor undo record is too large."));
        }
        let file = OpenOptions::new()
            .read(true)
            .custom_flags(nofollow_flag())
            .open(&path)
            .map_err(|_| FixError::Failed("Could not open doctor undo record."))?;
        let mut bytes = Vec::new();
        file.take(MAX_JSON_BYTES + 1)
            .read_to_end(&mut bytes)
            .map_err(|_| FixError::Failed("Could not read doctor undo record."))?;
        let doc = crate::json_once::parse(&bytes, false)
            .map_err(|_| FixError::Failed("Doctor undo record is corrupt."))?;
        let obj = doc
            .as_object()
            .ok_or(FixError::Failed("Doctor undo record is corrupt."))?;
        if obj.get("schema").and_then(Value::as_str) != Some(RECORD_SCHEMA) {
            return Err(FixError::Failed("Doctor undo record has unknown schema."));
        }
        if obj.get("undone_at").is_some_and(|v| v.is_string()) {
            continue;
        }
        let created_at = obj
            .get("created_at")
            .and_then(Value::as_str)
            .ok_or(FixError::Failed("Doctor undo record is corrupt."))?
            .to_owned();
        let created_state_dir = obj
            .get("created_state_dir")
            .and_then(Value::as_bool)
            .ok_or(FixError::Failed("Doctor undo record is corrupt."))?;
        let raw_entries = obj
            .get("entries")
            .and_then(Value::as_array)
            .ok_or(FixError::Failed("Doctor undo record is corrupt."))?;
        let parsed: Vec<UndoEntry> = raw_entries
            .iter()
            .map(|i| validate_undo_entry(state_dir, uid, i))
            .collect::<Result<_, _>>()?;

        let mut ordered: Vec<&UndoEntry> = parsed.iter().filter(|e| e.rel_path != ".").collect();
        ordered.extend(parsed.iter().filter(|e| e.rel_path == "."));
        let mut restored: Vec<(&UndoEntry, u32)> = Vec::new();
        for entry in ordered {
            let before = fs::symlink_metadata(&entry.abs_path)
                .map_err(|_| FixError::Failed("State entry vanished during undo."))?
                .mode()
                & 0o7777;
            if fs::set_permissions(
                &entry.abs_path,
                fs::Permissions::from_mode(entry.previous_mode),
            )
            .is_err()
            {
                for (prev, old) in restored.iter().rev() {
                    let _ = fs::set_permissions(&prev.abs_path, fs::Permissions::from_mode(*old));
                }
                return Err(FixError::Failed("Could not restore state folder modes."));
            }
            restored.push((entry, before));
        }

        let (undone_utc, _) = now_utc();
        let updated = FixRecordJson {
            schema: RECORD_SCHEMA,
            created_at,
            created_state_dir,
            undone_at: Some(undone_utc),
            entries: parsed
                .iter()
                .map(|e| FixEntryJson {
                    path: e.rel_path.clone(),
                    previous_mode: e.previous_mode,
                    applied_mode: e.applied_mode,
                    kind: e.kind.clone(),
                })
                .collect(),
        };
        let mut out_bytes = serde_json::to_vec(&updated)
            .map_err(|_| FixError::Failed("Could not update doctor undo record."))?;
        out_bytes.push(b'\n');
        let (tmp_path, mut tmp_file) = create_temp_file(&doctor_dir)?;
        let res = tmp_file
            .write_all(&out_bytes)
            .and_then(|()| tmp_file.sync_all())
            .and_then(|()| {
                drop(tmp_file);
                fs::rename(&tmp_path, &path)
            });
        if res.is_err() {
            let _ = fs::remove_file(&tmp_path);
            return Err(FixError::Failed("Could not update doctor undo record."));
        }
        return Ok(restored.len());
    }
    Err(FixError::Refused("No doctor fix record available to undo."))
}

fn validate_undo_entry(state_dir: &Path, uid: u32, item: &Value) -> Result<UndoEntry, FixError> {
    let map = item
        .as_object()
        .ok_or(FixError::Failed("Doctor undo entry is corrupt."))?;
    let rel = map
        .get("path")
        .and_then(Value::as_str)
        .ok_or(FixError::Failed("Doctor undo entry missing path."))?;
    let previous_mode = map
        .get("previous_mode")
        .and_then(Value::as_u64)
        .and_then(|m| u32::try_from(m).ok())
        .filter(|&m| m <= 0o7777)
        .ok_or(FixError::Failed("Doctor undo entry has invalid mode."))?;
    let applied_mode = map
        .get("applied_mode")
        .and_then(Value::as_u64)
        .and_then(|m| u32::try_from(m).ok())
        .filter(|&m| m <= 0o7777)
        .ok_or(FixError::Failed("Doctor undo entry has invalid mode."))?;
    let kind = map
        .get("kind")
        .and_then(Value::as_str)
        .filter(|&k| k == "dir" || k == "file")
        .ok_or(FixError::Failed("Doctor undo entry has invalid kind."))?;
    let abs_path = resolve_safe_member(state_dir, rel, uid, kind)?;
    Ok(UndoEntry {
        rel_path: rel.to_owned(),
        abs_path,
        previous_mode,
        applied_mode,
        kind: kind.to_owned(),
    })
}

fn resolve_safe_member(
    state_dir: &Path,
    rel: &str,
    uid: u32,
    kind: &str,
) -> Result<PathBuf, FixError> {
    if rel == "." {
        if kind != "dir" {
            return Err(FixError::Refused(
                "Refused: undo entry for state folder is not a directory.",
            ));
        }
        verify_owned_dir(state_dir, uid)?;
        return Ok(state_dir.to_path_buf());
    }
    if rel.is_empty() || rel.starts_with('/') || rel.contains('\0') {
        return Err(FixError::Refused(
            "Refused: undo record targets an unsafe or external path.",
        ));
    }
    let mut current = state_dir.to_path_buf();
    let mut depth = 0usize;
    for comp in Path::new(rel).components() {
        match comp {
            Component::Normal(part) => {
                depth += 1;
                current.push(part);
                let meta = fs::symlink_metadata(&current).map_err(|_| {
                    FixError::Refused("Refused: undo target is missing or unreadable.")
                })?;
                if meta.file_type().is_symlink() || meta.uid() != uid {
                    return Err(FixError::Refused(
                        "Refused: undo target crosses a symlink or another user's entry.",
                    ));
                }
            }
            _ => {
                return Err(FixError::Refused(
                    "Refused: undo record targets an unsafe or external path.",
                ));
            }
        }
    }
    if depth == 0 {
        return Err(FixError::Refused(
            "Refused: undo record targets an unsafe or external path.",
        ));
    }
    let meta = fs::symlink_metadata(&current)
        .map_err(|_| FixError::Refused("Refused: undo target is missing."))?;
    let ok = match kind {
        "dir" => meta.file_type().is_dir(),
        "file" => meta.file_type().is_file(),
        _ => false,
    };
    if !ok {
        return Err(FixError::Refused("Refused: undo target changed file type."));
    }
    Ok(current)
}

fn now_utc() -> (String, String) {
    let since = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default();
    let secs = i64::try_from(since.as_secs()).unwrap_or(0);
    let micros = since.subsec_micros();
    let (days, rem) = (secs.div_euclid(86_400), secs.rem_euclid(86_400));
    let z = days + 719_468;
    let (era, doe) = (z.div_euclid(146_097), z.rem_euclid(146_097));
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + i64::from(month <= 2);
    let (hour, min, sec) = (rem / 3_600, (rem % 3_600) / 60, rem % 60);
    (
        format!("{year:04}-{month:02}-{day:02}T{hour:02}:{min:02}:{sec:02}.{micros:06}Z"),
        format!("{year:04}{month:02}{day:02}T{hour:02}{min:02}{sec:02}.{micros:06}Z"),
    )
}

fn prompt_tty_yes(plan: &FixPlan, stderr: &mut dyn Write) -> bool {
    let preview = format_plan("Planned auto fixes:", plan);
    if stderr.write_all(preview.as_bytes()).is_err()
        || write!(stderr, "Apply these fixes? Type exact 'yes' to continue: ").is_err()
        || stderr.flush().is_err()
    {
        return false;
    }
    let stdin = io::stdin();
    let mut reader = io::BufReader::new(stdin.lock().take(PROMPT_MAX_BYTES));
    let mut line = String::new();
    if reader.read_line(&mut line).is_err() {
        return false;
    }
    line.trim_end_matches('\n').trim_end_matches('\r') == "yes"
}

fn format_plan(heading: &str, plan: &FixPlan) -> String {
    let mut out = format!("{heading}\n");
    if plan.create_state_dir {
        out.push_str("  create OpenWiz state folder (mode 0700)\n");
    }
    for op in &plan.ops {
        let _ = writeln!(
            out,
            "  chmod {:04o} -> {:04o} ({}) {}",
            op.previous_mode,
            op.target_mode,
            op.kind,
            clean(&op.rel_path)
        );
    }
    out
}

fn write_preview_or_report(
    report: &Report,
    json: bool,
    note: &str,
    stdout: &mut dyn Write,
    stderr: &mut dyn Write,
) -> i32 {
    if json {
        let _ = stderr.write_all(note.as_bytes());
        write_report(report, true, None, stdout, stderr)
    } else {
        write_report(report, false, Some(note), stdout, stderr)
    }
}

fn write_report(
    report: &Report,
    json: bool,
    footer: Option<&str>,
    stdout: &mut dyn Write,
    stderr: &mut dyn Write,
) -> i32 {
    let rendered = if json {
        match serde_json::to_string(report) {
            Ok(mut text) => {
                text.push('\n');
                text
            }
            Err(_) => {
                return emit_error(
                    true,
                    EXIT_READ_FAILED,
                    "read_failed",
                    "Could not format doctor report.",
                    stdout,
                    stderr,
                );
            }
        }
    } else {
        render_text(report, footer)
    };
    if stdout
        .write_all(rendered.as_bytes())
        .and_then(|()| stdout.flush())
        .is_err()
    {
        let _ = writeln!(stderr, "openwiz doctor: could not write output");
        return EXIT_READ_FAILED;
    }
    EXIT_OK
}

fn render_text(report: &Report, footer: Option<&str>) -> String {
    let mut out = String::from("openwiz doctor\n");
    for check in &report.checks {
        let state = match check.state {
            CheckState::Ok => "ok",
            CheckState::Warn => "warn",
            CheckState::Fail => "fail",
            CheckState::Unknown => "unknown",
        };
        let _ = writeln!(out, "  {:<12} {:<8} {}", check.id, state, check.detail);
        if let Some(fix) = &check.fix {
            let kind = match fix.kind {
                FixKind::Auto => "auto",
                FixKind::Command => "command",
                FixKind::Manual => "manual",
            };
            let _ = writeln!(out, "    fix ({kind}): {}", clean(&fix.command));
        }
    }
    if let Some(note) = footer {
        out.push_str(note);
    }
    out
}

fn emit_fix_error(
    json: bool,
    err: FixError,
    stdout: &mut dyn Write,
    stderr: &mut dyn Write,
) -> i32 {
    match err {
        FixError::Refused(msg) => {
            emit_error(json, EXIT_REFUSED, "unavailable", msg, stdout, stderr)
        }
        FixError::Failed(msg) => {
            emit_error(json, EXIT_READ_FAILED, "read_failed", msg, stdout, stderr)
        }
    }
}

fn emit_error(
    json: bool,
    code: i32,
    kind: &str,
    message: &str,
    stdout: &mut dyn Write,
    stderr: &mut dyn Write,
) -> i32 {
    let safe = clean(message);
    if json {
        let doc = serde_json::json!({
            "schema": "openwiz.cli-error.v1",
            "command": "doctor",
            "exit_code": code,
            "error": { "kind": kind, "message": safe }
        });
        if writeln!(stdout, "{doc}")
            .and_then(|()| stdout.flush())
            .is_err()
        {
            let _ = writeln!(stderr, "openwiz doctor: could not write output");
            return EXIT_READ_FAILED;
        }
    } else {
        let _ = writeln!(stderr, "openwiz doctor: {safe}");
    }
    code
}
