use crate::response::{self, Request};
use openwiz_core::settings;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::fs;
use std::io::{self, Write};

use openwiz_core::ops::Clock;
use rustix::fs::{self as at, AtFlags, CWD, Mode, OFlags};
use rustix::io::Errno;
use std::fs::File;
use std::io::Read;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};

const SCHEMA: &str = "openwiz.settings-cli.v1";
const FILE: &str = ".openwiz/settings.json";

enum Failure {
    Missing,
    Usage(&'static str),
    Read(&'static str),
}

pub(crate) fn run(args: &[String], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    if args.first().is_some_and(|arg| arg == "set") {
        return run_set(args, stdout, stderr);
    }
    if args.first().is_some_and(|arg| arg == "restore") {
        return run_restore(args, stdout, stderr);
    }
    let request = Request {
        json: Request::for_command("settings", args).json,
        command: "settings.show",
    };
    response::run(&request, stdout, stderr, |stdout, stderr| {
        let (answer, exit) = match show(args) {
            Ok(answer) => (answer, 0),
            Err(Failure::Missing) if request.json => {
                (json!({"schema": SCHEMA, "kind": "missing"}), 3)
            }
            Err(failure) => {
                let (reason, code) = match failure {
                    Failure::Missing => ("Settings file is missing.", 3),
                    Failure::Usage(reason) => (reason, 2),
                    Failure::Read(reason) => (reason, 1),
                };
                let _ = writeln!(stderr, "openwiz: {reason}");
                return code;
            }
        };
        let value = if request.json {
            &answer
        } else if answer["kind"] == "show_path" {
            &answer["value"]
        } else {
            &answer["settings"]
        };
        if writeln!(stdout, "{value}")
            .and_then(|()| stdout.flush())
            .is_err()
        {
            return 1;
        }
        exit
    })
}

fn show(args: &[String]) -> Result<Value, Failure> {
    let Some(("show", tail)) = args.split_first().map(|(arg, tail)| (arg.as_str(), tail)) else {
        return Err(Failure::Usage("Expected settings show [<path>] [--json]."));
    };
    let mut path = None;
    let mut json = false;
    for arg in tail {
        if arg == "--json" && !json {
            json = true;
        } else if !arg.starts_with('-') && path.is_none() {
            path = Some((arg, path_parts(arg)?));
        } else {
            return Err(Failure::Usage("Expected settings show [<path>] [--json]."));
        }
    }
    let bytes = match fs::read(FILE) {
        Ok(bytes) => bytes,
        Err(error) if error.kind() == io::ErrorKind::NotFound => return Err(Failure::Missing),
        Err(_) => return Err(Failure::Read("Cannot read settings file.")),
    };
    let mut doc = crate::json_once::parse(&bytes, false)
        .map_err(|_| Failure::Read("Invalid settings JSON."))?;
    settings::read(&doc).map_err(Failure::Read)?;
    if path.as_ref().is_none_or(|(_, parts)| parts[0] == "keys") {
        let log = match fs::read_to_string(
            std::path::Path::new(".openwiz")
                .join("home")
                .join("key-use.log"),
        ) {
            Ok(log) => log,
            Err(error) if error.kind() == io::ErrorKind::NotFound => String::new(),
            Err(_) => return Err(Failure::Read("Cannot read settings key-use log.")),
        };
        let uses = use_times(&log)?;
        for (key, row) in doc["keys"].as_object_mut().expect("validated key map") {
            row["last_used_at"] = json!(uses.get(key.as_str()).copied().unwrap_or("never"));
        }
    }
    if let Some((raw, parts)) = path {
        let value = parts
            .iter()
            .try_fold(&doc, |value, part| value.as_object()?.get(part))
            .ok_or(Failure::Usage("Settings path selects no field."))?;
        Ok(json!({"schema": SCHEMA, "kind": "show_path", "path": raw, "value": value}))
    } else {
        Ok(json!({"schema": SCHEMA, "kind": "show", "settings": doc}))
    }
}

fn use_times(log: &str) -> Result<BTreeMap<&str, &str>, Failure> {
    let mut latest = BTreeMap::new();
    for line in log.lines() {
        let Some((key, time)) = line.split_once(' ') else {
            return Err(Failure::Read("Invalid settings key-use log."));
        };
        if !(1..=32).contains(&key.len())
            || !key
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
            || !settings::utc(time)
        {
            return Err(Failure::Read("Invalid settings key-use log."));
        }
        latest
            .entry(key)
            .and_modify(|prior| *prior = time.max(*prior))
            .or_insert(time);
    }
    Ok(latest)
}

fn path_parts(path: &str) -> Result<Vec<String>, Failure> {
    let invalid = || Failure::Usage("Invalid settings path.");
    let mut parts = Vec::new();
    let mut part = String::new();
    let mut chars = path.chars();
    while let Some(c) = chars.next() {
        match c {
            '.' if part.is_empty() => return Err(invalid()),
            '.' => parts.push(std::mem::take(&mut part)),
            '\\' => match chars.next() {
                Some(escaped @ ('.' | '\\')) => part.push(escaped),
                _ => return Err(invalid()),
            },
            c if c.is_control() || matches!(c, '\u{2028}' | '\u{2029}') => return Err(invalid()),
            c => part.push(c),
        }
    }
    if part.is_empty() {
        return Err(invalid());
    }
    parts.push(part);
    Ok(parts)
}

pub(crate) enum SetError {
    Missing,
    Usage(&'static str),
    Read(&'static str),
    Refused(&'static str),
}

const SET_USAGE: &str =
    "Expected settings set <path> <value> --by <settings tab|Wiz chat> [--json].";
const SETTINGS_NAME: &str = "settings.json";
const OWNER_FILE: Mode = Mode::from_raw_mode(0o600);
const SAFE_OPEN: OFlags = OFlags::NOFOLLOW
    .union(OFlags::CLOEXEC)
    .union(OFlags::NONBLOCK);

fn run_set(args: &[String], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    let flags = args.get(3..).unwrap_or(args);
    let request = Request {
        json: flags.iter().any(|flag| flag == "--json"),
        command: "settings.set",
    };
    response::run(&request, stdout, stderr, |stdout, stderr| {
        let (answer, exit) = match set(args) {
            Ok(answer) => (answer, 0),
            Err(SetError::Missing) if request.json => {
                (json!({"schema": SCHEMA, "kind": "missing"}), 3)
            }
            Err(SetError::Refused(reason)) if request.json => {
                let _ = writeln!(stderr, "openwiz: {reason}");
                (
                    json!({"schema": SCHEMA, "kind": "refused", "reason": reason}),
                    5,
                )
            }
            Err(failure) => {
                let (reason, exit) = match failure {
                    SetError::Missing => ("Settings file is missing.", 3),
                    SetError::Usage(reason) => (reason, 2),
                    SetError::Read(reason) => (reason, 1),
                    SetError::Refused(reason) => (reason, 5),
                };
                let _ = writeln!(stderr, "openwiz: {reason}");
                return exit;
            }
        };
        let result = if request.json {
            writeln!(stdout, "{answer}")
        } else {
            write_set_text(stdout, &answer)
        };
        if result.and_then(|()| stdout.flush()).is_err() {
            return 1;
        }
        exit
    })
}

fn write_set_text(out: &mut dyn Write, result: &Value) -> io::Result<()> {
    for row in result["changes"].as_array().into_iter().flatten() {
        let path = row["path"].as_str().unwrap_or_default();
        writeln!(out, "changed {path}: {} -> {}", row["old"], row["new"])?;
    }
    writeln!(out, "version {}", result["version"])
}

fn set(args: &[String]) -> Result<Value, SetError> {
    let [_, path, value, tail @ ..] = args else {
        return Err(SetError::Usage(SET_USAGE));
    };
    let by = match tail {
        [flag, by] | [flag, by, _] if flag == "--by" => {
            if tail.len() == 3 && tail[2] != "--json" {
                return Err(SetError::Usage(SET_USAGE));
            }
            by
        }
        [json, flag, by] if json == "--json" && flag == "--by" => by,
        _ => return Err(SetError::Usage(SET_USAGE)),
    };
    let by = settings::ChangedBy::parse(by).ok_or(SetError::Usage(SET_USAGE))?;
    let parts = path_parts(path).map_err(|_| SetError::Usage("Invalid settings path."))?;
    if matches!(
        parts[0].as_str(),
        "schema" | "version" | "history" | "changed_at" | "changed_by"
    ) {
        return Err(SetError::Refused(
            "Settings version metadata is managed by the writer.",
        ));
    }
    let value = match crate::json_once::parse(value.as_bytes(), false) {
        Ok(value) => value,
        Err(_) if serde_json::from_str::<Value>(value).is_ok() => {
            return Err(SetError::Refused("A settings member is repeated."));
        }
        Err(_) => Value::String(value.clone()),
    };
    write_settings(|current| {
        let mut doc = current.ok_or(SetError::Missing)?;
        settings::read(&doc).map_err(SetError::Read)?;
        let mut previous = doc.as_object().expect("validated settings").clone();
        previous.remove("schema");
        let history = previous.remove("history").expect("validated history");
        let prior_version = previous["version"].as_u64().expect("validated version");
        let Value::Array(history) = history else {
            unreachable!("validated history")
        };
        let (version, history) =
            settings::next_version(prior_version, history, Value::Object(previous))
                .map_err(SetError::Refused)?;
        let (member, parents) = parts.split_last().expect("nonempty path");
        let parent = parents
            .iter()
            .try_fold(&mut doc, |field, name| field.as_object_mut()?.get_mut(name))
            .and_then(Value::as_object_mut)
            .ok_or(SetError::Refused(
                "Settings path has no object at its parent.",
            ))?;
        let old = parent
            .insert(member.clone(), value.clone())
            .unwrap_or(Value::Null);
        doc["history"] = Value::Array(history);
        doc["version"] = json!(version);
        doc["changed_at"] = json!(crate::utc(crate::SystemClock.now()));
        doc["changed_by"] = json!(by.as_str());
        let result = json!({"schema": SCHEMA, "kind": "changed", "version": version,
                            "changes": [{"path": path, "old": old, "new": value}]});
        Ok((doc, vec![path.clone()], result))
    })
}

pub(crate) fn write_settings<T>(
    change: impl FnOnce(Option<Value>) -> Result<(Value, Vec<String>, T), SetError>,
) -> Result<T, SetError> {
    let directory = at::openat(
        CWD,
        ".openwiz",
        SAFE_OPEN | OFlags::DIRECTORY,
        Mode::empty(),
    )
    .map_err(|error| match error {
        Errno::NOENT => SetError::Missing,
        _ => SetError::Read("Cannot open the settings directory."),
    })?;
    let lock = at::openat(
        &directory,
        "settings.lock",
        SAFE_OPEN | OFlags::RDWR | OFlags::CREATE,
        OWNER_FILE,
    )
    .map(File::from)
    .map_err(|_| SetError::Read("Cannot open the settings lock."))?;
    if !lock.metadata().is_ok_and(|meta| meta.is_file()) || lock.lock().is_err() {
        return Err(SetError::Read("Cannot lock settings."));
    }
    let before_bytes = read_bytes_at(&directory, SETTINGS_NAME)?;
    let current = before_bytes
        .as_deref()
        .map(|bytes| {
            crate::json_once::parse(bytes, false)
                .map_err(|_| SetError::Read("Invalid settings JSON."))
        })
        .transpose()?;
    let (proposed, paths, result) = change(current.clone())?;
    let version = proposed["version"].as_u64().unwrap_or(0);
    let path_refs: Vec<&str> = paths.iter().map(String::as_str).collect();
    let encoded =
        encode_settings(&proposed).map_err(|_| SetError::Read("Cannot encode settings file."))?;
    let adapters = adapter_directory();
    let outcome = settings::write_checked(
        current.as_ref(),
        &proposed,
        || {
            read_json_at(CWD, openwiz_core::models::SNAPSHOT_FILE)
                .ok()
                .flatten()
                .and_then(|value| serde_json::from_value(value).ok())
        },
        |driver| {
            adapters
                .as_ref()
                .is_some_and(|root| driver_is_installed(root, driver))
        },
        || publish_bytes(&directory, &encoded),
        |plan| backup_settings(plan, &encoded),
        (version, &path_refs),
    );
    if let Err(settings::WriteError::Backup(_)) = &outcome {
        if let Some(previous) = before_bytes.as_deref() {
            let _ = publish_bytes(&directory, previous);
        } else {
            let _ = at::unlinkat(&directory, SETTINGS_NAME, AtFlags::empty());
        }
    }
    outcome.map_err(|failure| match failure {
        settings::WriteError::Refused(reason) => SetError::Refused(reason),
        settings::WriteError::Publish(_) => SetError::Read("Cannot write settings file."),
        settings::WriteError::Backup(_) => SetError::Read("Cannot commit settings backup."),
    })?;
    Ok(result)
}

fn read_bytes_at(
    directory: impl std::os::fd::AsFd,
    name: &str,
) -> Result<Option<Vec<u8>>, SetError> {
    let mut file = match at::openat(directory, name, SAFE_OPEN, Mode::empty()) {
        Ok(file) => File::from(file),
        Err(Errno::NOENT) => return Ok(None),
        Err(_) => return Err(SetError::Read("Cannot read settings file.")),
    };
    let mut bytes = Vec::new();
    if !file.metadata().is_ok_and(|meta| meta.is_file()) || file.read_to_end(&mut bytes).is_err() {
        return Err(SetError::Read("Cannot read settings file."));
    }
    Ok(Some(bytes))
}

fn read_json_at(directory: impl std::os::fd::AsFd, name: &str) -> Result<Option<Value>, SetError> {
    let mut file = match at::openat(directory, name, SAFE_OPEN, Mode::empty()) {
        Ok(file) => File::from(file),
        Err(Errno::NOENT) => return Ok(None),
        Err(_) => return Err(SetError::Read("Cannot read settings file.")),
    };
    let mut bytes = Vec::new();
    if !file.metadata().is_ok_and(|meta| meta.is_file()) || file.read_to_end(&mut bytes).is_err() {
        return Err(SetError::Read("Cannot read settings file."));
    }
    crate::json_once::parse(&bytes, false)
        .map(Some)
        .map_err(|_| SetError::Read("Invalid settings JSON."))
}

fn adapter_directory() -> Option<PathBuf> {
    if let Some(directory) = std::env::var_os("OPENWIZ_ADAPTERS").map(PathBuf::from) {
        return directory.is_absolute().then_some(directory);
    }
    if let Some(folder) = std::env::var_os("HOME")
        .map(PathBuf::from)
        .filter(|home| home.is_absolute())
        .map(|home| home.join(".local/lib/openwiz/drivers"))
        .filter(|path| path.is_dir())
    {
        return Some(folder);
    }
    Some(
        std::env::current_exe()
            .ok()?
            .parent()?
            .join("runtime/adapters"),
    )
}

fn driver_is_installed(root: &std::path::Path, name: &str) -> bool {
    let path = root.join(name).join("driver");
    fs::symlink_metadata(path)
        .is_ok_and(|meta| meta.is_file() && meta.permissions().mode() & 0o111 != 0)
}

fn encode_settings(document: &Value) -> io::Result<Vec<u8>> {
    let mut bytes = serde_json::to_vec_pretty(document)?;
    bytes.push(b'\n');
    Ok(bytes)
}

fn publish_bytes(directory: &impl std::os::fd::AsFd, bytes: &[u8]) -> io::Result<()> {
    static NEXT: AtomicU64 = AtomicU64::new(0);
    let (name, mut file) = loop {
        let sequence = NEXT.fetch_add(1, Ordering::Relaxed);
        let name = format!(".settings-{}-{sequence}.tmp", std::process::id());
        match at::openat(
            directory,
            name.as_str(),
            SAFE_OPEN | OFlags::WRONLY | OFlags::CREATE | OFlags::EXCL,
            OWNER_FILE,
        ) {
            Ok(fd) => break (name, File::from(fd)),
            Err(Errno::EXIST) => continue,
            Err(error) => return Err(error.into()),
        }
    };
    let result = (|| {
        file.write_all(bytes)?;
        file.sync_all()?;
        at::renameat(directory, name.as_str(), directory, SETTINGS_NAME)?;
        Ok(())
    })();
    if result.is_err() {
        let _ = at::unlinkat(directory, name.as_str(), AtFlags::empty());
    }
    result
}

const RESTORE_USAGE: &str = "Expected settings restore [--force] [--json].";
const OWNER_DIR: Mode = Mode::from_raw_mode(0o700);

fn git_command(dir: &std::path::Path, args: &[&str]) -> io::Result<std::process::Output> {
    let path =
        std::env::var_os("PATH").unwrap_or_else(|| std::ffi::OsString::from("/usr/bin:/bin"));
    std::process::Command::new("git")
        .env_clear()
        .env("PATH", path)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .env("GIT_TERMINAL_PROMPT", "0")
        .env("GIT_NO_LAZY_FETCH", "1")
        .env("GIT_OPTIONAL_LOCKS", "0")
        .args([
            "-c",
            "core.fsmonitor=false",
            "-c",
            "user.name=OpenWiz",
            "-c",
            "user.email=openwiz@users.noreply.github.com",
        ])
        .arg("-C")
        .arg(dir)
        .args(args)
        .output()
}

fn git_ok(dir: &std::path::Path, args: &[&str]) -> io::Result<Vec<u8>> {
    let out = git_command(dir, args)?;
    if !out.status.success() {
        return Err(io::Error::other("git command failed"));
    }
    Ok(out.stdout)
}

struct WorktreeGuard {
    repo: PathBuf,
    path: PathBuf,
}

impl Drop for WorktreeGuard {
    fn drop(&mut self) {
        if let Some(target) = self.path.to_str() {
            let _ = git_command(&self.repo, &["worktree", "remove", "--force", target]);
        }
        let _ = fs::remove_dir_all(&self.path);
    }
}

fn backup_settings(plan: &settings::BackupPlan, bytes: &[u8]) -> io::Result<()> {
    let repo = std::env::current_dir()?;
    if !repo.join(".git").exists() {
        return Ok(());
    }
    let full_ref = format!("refs/heads/{}", plan.branch);
    let head_ref = git_command(&repo, &["symbolic-ref", "--quiet", "HEAD"])?;
    if head_ref.status.success() && String::from_utf8_lossy(&head_ref.stdout).trim() == full_ref {
        return Err(io::Error::other("backup branch is currently checked out"));
    }
    let verify = git_command(
        &repo,
        &[
            "rev-parse",
            "--verify",
            "--quiet",
            &format!("{full_ref}^{{commit}}"),
        ],
    )?;
    let prior_commit = if verify.status.success() {
        Some(String::from_utf8_lossy(&verify.stdout).trim().to_owned())
    } else if verify.stderr.is_empty() {
        None
    } else {
        return Err(io::Error::other("cannot read backup branch"));
    };
    static WT_SEQ: AtomicU64 = AtomicU64::new(0);
    let wt_path = loop {
        let seq = WT_SEQ.fetch_add(1, Ordering::Relaxed);
        let candidate =
            std::env::temp_dir().join(format!("openwiz-settings-wt-{}-{seq}", std::process::id()));
        if !candidate.exists() {
            break candidate;
        }
    };
    let wt_str = wt_path
        .to_str()
        .ok_or_else(|| io::Error::other("invalid worktree path"))?;
    let _guard = WorktreeGuard {
        repo: repo.clone(),
        path: wt_path.clone(),
    };
    if let Some(ref old_sha) = prior_commit {
        git_ok(&repo, &["worktree", "add", "--detach", wt_str, old_sha])?;
        for entry in fs::read_dir(&wt_path)? {
            let entry = entry?;
            if entry.file_name() == ".git" {
                continue;
            }
            let path = entry.path();
            if path.is_dir() {
                fs::remove_dir_all(path)?;
            } else {
                fs::remove_file(path)?;
            }
        }
    } else {
        git_ok(
            &repo,
            &["worktree", "add", "--detach", "--no-checkout", wt_str],
        )?;
        git_ok(&wt_path, &["checkout", "--orphan", plan.branch])?;
        git_ok(&wt_path, &["read-tree", "--empty"])?;
    }
    let target = wt_path.join(plan.file);
    if let Some(parent) = target.parent() {
        fs::create_dir_all(parent)?;
    }
    fs::write(&target, bytes)?;
    fs::set_permissions(&target, fs::Permissions::from_mode(0o600))?;
    if prior_commit.is_some() {
        git_ok(&wt_path, &["add", "-A"])?;
    }
    git_ok(&wt_path, &["add", "-f", "--", plan.file])?;
    git_ok(
        &wt_path,
        &[
            "commit",
            "--no-gpg-sign",
            "--no-verify",
            "-m",
            &plan.message,
        ],
    )?;
    if let Some(ref old_sha) = prior_commit {
        let new_sha = String::from_utf8_lossy(&git_ok(&wt_path, &["rev-parse", "HEAD"])?)
            .trim()
            .to_owned();
        git_ok(&repo, &["update-ref", &full_ref, &new_sha, old_sha])?;
    }
    Ok(())
}

fn run_restore(args: &[String], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    let request = Request {
        json: args.iter().skip(1).any(|flag| flag == "--json"),
        command: "settings.restore",
    };
    response::run(&request, stdout, stderr, |stdout, stderr| {
        let (answer, exit) = match restore(args) {
            Ok(version) => (
                json!({"schema": SCHEMA, "kind": "restored", "version": version}),
                0,
            ),
            Err(SetError::Missing) if request.json => {
                (json!({"schema": SCHEMA, "kind": "missing"}), 3)
            }
            Err(SetError::Refused(reason)) if request.json => {
                let _ = writeln!(stderr, "openwiz: {reason}");
                (
                    json!({"schema": SCHEMA, "kind": "refused", "reason": reason}),
                    5,
                )
            }
            Err(failure) => {
                let (reason, exit) = match failure {
                    SetError::Missing => ("Settings backup is missing.", 3),
                    SetError::Usage(reason) => (reason, 2),
                    SetError::Read(reason) => (reason, 1),
                    SetError::Refused(reason) => (reason, 5),
                };
                let _ = writeln!(stderr, "openwiz: {reason}");
                return exit;
            }
        };
        let result = if request.json {
            writeln!(stdout, "{answer}")
        } else {
            writeln!(stdout, "version {}", answer["version"])
        };
        if result.and_then(|()| stdout.flush()).is_err() {
            return 1;
        }
        exit
    })
}

fn restore(args: &[String]) -> Result<u64, SetError> {
    let mut force = false;
    let mut json = false;
    for arg in args.iter().skip(1) {
        if arg == "--force" && !force {
            force = true;
        } else if arg == "--json" && !json {
            json = true;
        } else {
            return Err(SetError::Usage(RESTORE_USAGE));
        }
    }
    let repo =
        std::env::current_dir().map_err(|_| SetError::Read("Cannot determine home directory."))?;
    if !repo.join(".git").exists() {
        return Err(SetError::Missing);
    }
    let full_ref = format!("refs/heads/{}", settings::BACKUP_BRANCH);
    let verify = git_command(
        &repo,
        &[
            "rev-parse",
            "--verify",
            "--quiet",
            &format!("{full_ref}^{{commit}}"),
        ],
    )
    .map_err(|_| SetError::Read("Cannot read settings backup branch."))?;
    if !verify.status.success() {
        return if verify.stderr.is_empty() {
            Err(SetError::Missing)
        } else {
            Err(SetError::Read("Cannot read settings backup branch."))
        };
    }
    let spec = format!("{full_ref}:{}", settings::BACKUP_FILE);
    let exists_in_branch = git_command(&repo, &["cat-file", "-e", &spec])
        .map_err(|_| SetError::Read("Cannot read settings backup branch."))?;
    if !exists_in_branch.status.success() {
        return Err(SetError::Missing);
    }
    let bytes = git_ok(&repo, &["show", &spec])
        .map_err(|_| SetError::Read("Cannot read settings backup file."))?;
    let doc = crate::json_once::parse(&bytes, false)
        .map_err(|_| SetError::Read("Invalid settings JSON."))?;
    let _ = at::mkdirat(CWD, ".openwiz", OWNER_DIR);
    let directory = at::openat(
        CWD,
        ".openwiz",
        SAFE_OPEN | OFlags::DIRECTORY,
        Mode::empty(),
    )
    .map_err(|_| SetError::Read("Cannot open the settings directory."))?;
    let lock = at::openat(
        &directory,
        "settings.lock",
        SAFE_OPEN | OFlags::RDWR | OFlags::CREATE,
        OWNER_FILE,
    )
    .map(File::from)
    .map_err(|_| SetError::Read("Cannot open the settings lock."))?;
    if !lock.metadata().is_ok_and(|meta| meta.is_file()) || lock.lock().is_err() {
        return Err(SetError::Read("Cannot lock settings."));
    }
    let exists = match at::openat(&directory, SETTINGS_NAME, SAFE_OPEN, Mode::empty()) {
        Ok(_) => true,
        Err(Errno::NOENT) => false,
        Err(_) => return Err(SetError::Read("Cannot inspect existing settings file.")),
    };
    if exists && !force {
        return Err(SetError::Refused(
            "Settings file already exists; pass --force to replace it.",
        ));
    }
    let version = settings::check_restore(&doc, exists, force).map_err(SetError::Read)?;
    publish_bytes(&directory, &bytes).map_err(|_| SetError::Read("Cannot write settings file."))?;
    Ok(version)
}
