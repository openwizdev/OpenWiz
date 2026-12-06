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
    if matches!(args.first().map(String::as_str), Some("undo" | "history")) {
        return run_history_command(args, stdout, stderr);
    }
    if args.first().is_some_and(|arg| arg == "set") {
        return run_set(args, stdout, stderr);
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
        Ok((doc, result))
    })
}

pub(crate) fn write_settings<T>(
    change: impl FnOnce(Option<Value>) -> Result<(Value, T), SetError>,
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
    let current = read_json_at(&directory, SETTINGS_NAME)?;
    let (proposed, result) = change(current.clone())?;
    let adapters = adapter_directory();
    settings::write_checked(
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
        || publish_settings(&directory, &proposed),
    )
    .map_err(|failure| match failure {
        settings::WriteError::Refused(reason) => SetError::Refused(reason),
        settings::WriteError::Publish(_) => SetError::Read("Cannot write settings file."),
    })?;
    Ok(result)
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

fn publish_settings(directory: &impl std::os::fd::AsFd, document: &Value) -> io::Result<()> {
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
        serde_json::to_writer_pretty(&mut file, document)?;
        file.write_all(b"\n")?;
        file.sync_all()?;
        at::renameat(directory, name.as_str(), directory, SETTINGS_NAME)?;
        Ok(())
    })();
    if result.is_err() {
        let _ = at::unlinkat(directory, name.as_str(), AtFlags::empty());
    }
    result
}

fn run_history_command(args: &[String], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    let is_undo = args[0] == "undo";
    let request = Request {
        json: args.iter().any(|arg| arg == "--json"),
        command: if is_undo {
            "settings.undo"
        } else {
            "settings.history"
        },
    };
    response::run(&request, stdout, stderr, |stdout, stderr| {
        let outcome = if is_undo {
            undo(&args[1..])
        } else {
            history(&args[1..])
        };
        let (answer, code) = match outcome {
            Ok(answer) => (answer, 0),
            Err(SetError::Missing) if request.json => {
                (json!({"schema": SCHEMA, "kind": "missing"}), 3)
            }
            Err(error) => {
                let (reason, code) = match error {
                    SetError::Missing => ("Settings file is missing.", 3),
                    SetError::Usage(reason) => (reason, 2),
                    SetError::Read(reason) => (reason, 1),
                    SetError::Refused(reason) => (reason, 5),
                };
                let _ = writeln!(stderr, "openwiz: {reason}");
                if !request.json || code != 5 {
                    return code;
                }
                (
                    json!({"schema": SCHEMA, "kind": "refused", "reason": reason}),
                    code,
                )
            }
        };
        let written = if request.json {
            writeln!(stdout, "{answer}")
        } else if is_undo {
            write_set_text(stdout, &answer)
        } else {
            answer["entries"]
                .as_array()
                .expect("history entries")
                .iter()
                .try_for_each(|entry| writeln!(stdout, "{entry}"))
        };
        if written.and_then(|()| stdout.flush()).is_ok() {
            code
        } else {
            1
        }
    })
}

fn undo(mut args: &[String]) -> Result<Value, SetError> {
    const USAGE: SetError =
        SetError::Usage("Expected settings undo [<n>] --by <settings tab|Wiz chat> [--json].");
    let mut steps = 1;
    if let Some((count, tail)) = args.split_first()
        && !count.starts_with('-')
    {
        if !count.bytes().all(|byte| byte.is_ascii_digit())
            || count.bytes().all(|byte| byte == b'0')
        {
            return Err(USAGE);
        }
        steps = count.parse().unwrap_or(usize::MAX);
        args = tail;
    }
    let by = match args {
        [flag, by] if flag == "--by" => by,
        [flag, by, json] | [json, flag, by] if flag == "--by" && json == "--json" => by,
        _ => return Err(USAGE),
    };
    let by = settings::ChangedBy::parse(by).ok_or(USAGE)?;
    write_settings(|current| {
        let mut current = current.ok_or(SetError::Missing)?;
        settings::read(&current).map_err(SetError::Read)?;
        let version = current["version"].as_u64().expect("validated version");
        let fields = current.as_object_mut().expect("validated document");
        let schema = fields.remove("schema").expect("validated schema");
        let Some(Value::Array(versions)) = fields.remove("history") else {
            unreachable!("validated history")
        };
        let mut target = settings::history::steps_back(&versions, steps)
            .ok_or(SetError::Refused(
                "The requested settings version is outside the retained history.",
            ))?
            .clone();
        let changes: Vec<Value> = settings_changes(&current, &target)
            .into_iter()
            .map(|(path, old, new)| json!({ "path": path, "old": old, "new": new }))
            .collect();
        let (version, versions) =
            settings::next_version(version, versions, current).map_err(SetError::Refused)?;
        target["schema"] = schema;
        target["version"] = json!(version);
        target["changed_at"] = json!(crate::utc(crate::SystemClock.now()));
        target["changed_by"] = json!(by.as_str());
        target["history"] = Value::Array(versions);
        Ok((
            target,
            json!({"schema": SCHEMA, "kind": "changed", "version": version, "changes": changes}),
        ))
    })
}

fn history(args: &[String]) -> Result<Value, SetError> {
    if !(args.is_empty() || args.len() == 1 && args[0] == "--json") {
        return Err(SetError::Usage("Expected settings history [--json]."));
    }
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
    let doc = read_json_at(&directory, SETTINGS_NAME)?.ok_or(SetError::Missing)?;
    settings::read(&doc).map_err(SetError::Read)?;
    let versions = doc["history"].as_array().expect("validated history");
    let entries: Vec<Value> = settings::history::newest_first(versions)
        .map(|(prior, entry)| {
            let paths: Vec<_> = prior
                .map(|prior| settings_changes(prior, entry))
                .unwrap_or_default()
                .into_iter()
                .map(|(path, _, _)| path)
                .collect();
            json!({"version": entry["version"], "changed_at": entry["changed_at"],
                   "changed_by": entry["changed_by"], "paths": paths})
        })
        .collect();
    Ok(json!({"schema": SCHEMA, "kind": "history", "entries": entries}))
}

type SettingChange<'a> = (String, Option<&'a Value>, Option<&'a Value>);

fn settings_changes<'a>(before: &'a Value, after: &'a Value) -> Vec<SettingChange<'a>> {
    let mut changes = Vec::new();
    compare_fields(
        before.as_object().expect("validated settings"),
        after.as_object().expect("validated settings"),
        "",
        &mut changes,
    );
    changes
}

fn compare_fields<'a>(
    before: &'a serde_json::Map<String, Value>,
    after: &'a serde_json::Map<String, Value>,
    parent: &str,
    changes: &mut Vec<SettingChange<'a>>,
) {
    let members: std::collections::BTreeSet<_> = before.keys().chain(after.keys()).collect();
    for member in members {
        if parent.is_empty()
            && matches!(
                member.as_str(),
                "schema" | "history" | "version" | "changed_at" | "changed_by"
            )
        {
            continue;
        }
        let old = before.get(member);
        let new = after.get(member);
        if old == new {
            continue;
        }
        let escaped = member.replace('\\', "\\\\").replace('.', "\\.");
        let path = if parent.is_empty() {
            escaped
        } else {
            format!("{parent}.{escaped}")
        };
        if let (Some(Value::Object(old)), Some(Value::Object(new))) = (old, new) {
            compare_fields(old, new, &path, changes);
        } else {
            changes.push((path, old, new));
        }
    }
}
