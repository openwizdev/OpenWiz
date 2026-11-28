use crate::response::{self, Request};
use openwiz_core::settings;
use serde_json::{Value, json};
use std::collections::BTreeMap;
use std::fs;
use std::io::{self, Write};

const SCHEMA: &str = "openwiz.settings-cli.v1";
const FILE: &str = ".openwiz/settings.json";

enum Failure {
    Missing,
    Usage(&'static str),
    Read(&'static str),
}

pub(crate) fn run(args: &[String], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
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
