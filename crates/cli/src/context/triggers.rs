//! Which skills triggered over the window, per the contract's "Which skills triggered" rules
//! (`contracts/context-window.v1.md`). Only listed skill names leave a log line: nothing else from
//! a log is kept, printed or passed on, and a log that can't be read or parsed makes the counts it
//! could affect `unknown`, never zero.

use std::collections::BTreeMap;
use std::fs;
use std::io::ErrorKind;
use std::path::{Component, Path, PathBuf};
use std::time::UNIX_EPOCH;

use serde_json::Value;

use super::report::{AgentEntry, AgentName, AgentState, Kind, Triggers, TriggersUnknown};
use super::{Context, window_start};

const CODEX_NAME_CHAR_CAP: usize = 64;

/// Fills every listed skill's `triggers` with its count over the window, or `unknown`.
pub fn fill(context: &Context, agents: &mut [AgentEntry]) {
    for entry in agents {
        let AgentState::Installed { items, .. } = &mut entry.state else {
            continue;
        };
        let listed: Vec<String> = items
            .iter()
            .filter(|item| item.kind == Kind::Skill)
            .map(|item| item.name.clone())
            .collect();
        if listed.is_empty() {
            continue;
        }
        let window = Window {
            from: window_start(context.now),
            to: context.now,
        };
        let counted = match entry.agent {
            AgentName::ClaudeCode => claude(context, &listed, window),
            AgentName::Codex => codex(context, &listed, window),
        };
        for item in items.iter_mut().filter(|item| item.kind == Kind::Skill) {
            item.triggers = Some(match &counted {
                Ok(counts) => Triggers::Count {
                    value: counts.get(&item.name).copied().unwrap_or(0),
                },
                Err(reason) => Triggers::Unknown { reason: *reason },
            });
        }
    }
}

#[derive(Clone, Copy)]
struct Window {
    from: u64,
    to: u64,
}

impl Window {
    fn holds(self, line: &Value) -> bool {
        line.get("timestamp")
            .and_then(Value::as_str)
            .and_then(parse_time)
            .is_some_and(|at| self.from <= at && at <= self.to)
    }
}

type Counts = Result<BTreeMap<String, u64>, TriggersUnknown>;

fn config_dir(moved: &Option<PathBuf>, home: &Option<PathBuf>, default: &str) -> Option<PathBuf> {
    moved
        .clone()
        .or_else(|| home.as_ref().map(|h| h.join(default)))
}

fn inside(cwd: Option<&str>, root: &Path) -> bool {
    cwd.is_some_and(|cwd| Path::new(cwd).starts_with(root))
}

/// One log file's lines, or why it can't be read: `unparseable-log` for bytes that are not
/// UTF-8 JSON, `unreadable` for anything the file system refuses.
fn lines(path: &Path) -> Result<Vec<Value>, TriggersUnknown> {
    let bytes = fs::read(path).map_err(|_| TriggersUnknown::Unreadable)?;
    bytes
        .split(|&b| b == b'\n')
        .filter(|line| !line.iter().all(u8::is_ascii_whitespace))
        .map(|line| serde_json::from_slice(line).map_err(|_| TriggersUnknown::UnparseableLog))
        .collect()
}

fn claude(context: &Context, listed: &[String], window: Window) -> Counts {
    let Some(config) = config_dir(&context.claude_config_dir, &context.home, ".claude") else {
        return Err(TriggersUnknown::NotRead);
    };
    let key: String = context
        .root
        .to_string_lossy()
        .chars()
        .map(|c| if c.is_ascii_alphanumeric() { c } else { '-' })
        .collect();
    let mut counts = zero(listed);
    let mut files = match fs::read_dir(config.join("projects").join(key)) {
        Ok(entries) => entries
            .map(|e| e.map(|e| e.path()))
            .collect::<Result<Vec<_>, _>>()
            .map_err(|_| TriggersUnknown::Unreadable)?,
        Err(err) if err.kind() == ErrorKind::NotFound => return Ok(counts),
        Err(_) => return Err(TriggersUnknown::Unreadable),
    };
    files.retain(|p| p.extension().is_some_and(|e| e == "jsonl") && !p.is_dir());
    files.sort();
    for file in files {
        for line in lines(&file)? {
            if !window.holds(&line)
                || !inside(line.get("cwd").and_then(Value::as_str), &context.root)
            {
                continue;
            }
            let content = line.pointer("/message/content");
            match line.get("type").and_then(Value::as_str) {
                Some("assistant") => {
                    for block in content.and_then(Value::as_array).into_iter().flatten() {
                        if block.get("type").and_then(Value::as_str) == Some("tool_use")
                            && block.get("name").and_then(Value::as_str) == Some("Skill")
                        {
                            let skill = block.pointer("/input/skill").and_then(Value::as_str);
                            bump(&mut counts, skill);
                        }
                    }
                }
                Some("user") => {
                    let texts: Vec<&str> = match content {
                        Some(Value::String(text)) => vec![text],
                        Some(Value::Array(blocks)) => blocks
                            .iter()
                            .filter(|b| b.get("type").and_then(Value::as_str) == Some("text"))
                            .filter_map(|b| b.get("text").and_then(Value::as_str))
                            .collect(),
                        _ => Vec::new(),
                    };
                    for text in texts {
                        for name in slash_commands(text) {
                            bump(&mut counts, Some(name));
                        }
                    }
                }
                _ => {}
            }
        }
    }
    Ok(counts)
}

fn slash_commands(text: &str) -> impl Iterator<Item = &str> {
    const OPEN: &str = "<command-name>/";
    const CLOSE: &str = "</command-name>";
    text.match_indices(OPEN).filter_map(|(at, _)| {
        let rest = &text[at + OPEN.len()..];
        rest.find(CLOSE).map(|end| &rest[..end])
    })
}

fn zero(listed: &[String]) -> BTreeMap<String, u64> {
    listed.iter().map(|name| (name.clone(), 0)).collect()
}

/// Counts one trigger of `name` only when it is a listed skill; any other text is dropped.
fn bump(counts: &mut BTreeMap<String, u64>, name: Option<&str>) {
    if let Some(count) = name.and_then(|name| counts.get_mut(name)) {
        *count += 1;
    }
}

fn codex(context: &Context, listed: &[String], window: Window) -> Counts {
    let Some(config) = config_dir(&context.codex_home, &context.home, ".codex") else {
        return Err(TriggersUnknown::NotRead);
    };
    let skills = codex_skill_files(context, &config, listed);
    let mut counts = zero(listed);
    let mut files = Vec::new();
    rollouts(&config.join("sessions"), &mut files)?;
    files.sort();
    for file in files {
        let fresh = fs::metadata(&file)
            .and_then(|m| m.modified())
            .ok()
            .and_then(|at| at.duration_since(UNIX_EPOCH).ok())
            .is_none_or(|at| at.as_secs() >= window.from);
        if !fresh {
            // Not changed inside the window, so none of its lines can be: skipped unread.
            continue;
        }
        if file.to_string_lossy().ends_with(".jsonl.zst") {
            // OpenWiz can't read a compressed rollout, and this one could hold reads in the window.
            return Err(TriggersUnknown::Unreadable);
        }
        let lines = lines(&file)?;
        let Some(meta) = lines
            .first()
            .filter(|l| l.get("type").and_then(Value::as_str) == Some("session_meta"))
        else {
            return Err(TriggersUnknown::UnparseableLog);
        };
        if !inside(
            meta.pointer("/payload/cwd").and_then(Value::as_str),
            &context.root,
        ) {
            continue;
        }
        for line in &lines[1..] {
            if !window.holds(line)
                || line.get("type").and_then(Value::as_str) != Some("response_item")
            {
                continue;
            }
            let payload = line.get("payload");
            let call = payload.and_then(|p| p.get("type")).and_then(Value::as_str);
            if !matches!(call, Some("function_call" | "custom_tool_call")) {
                continue;
            }
            let texts: Vec<&str> = ["arguments", "input"]
                .iter()
                .filter_map(|field| payload.and_then(|p| p.get(*field)).and_then(Value::as_str))
                .collect();
            for (path, name) in &skills {
                if texts.iter().any(|text| holds_path(text, path)) {
                    bump(&mut counts, Some(name));
                }
            }
        }
    }
    Ok(counts)
}

fn rollouts(dir: &Path, out: &mut Vec<PathBuf>) -> Result<(), TriggersUnknown> {
    let entries = match fs::read_dir(dir) {
        Ok(entries) => entries,
        Err(err) if err.kind() == ErrorKind::NotFound => return Ok(()),
        Err(_) => return Err(TriggersUnknown::Unreadable),
    };
    for entry in entries {
        let entry = entry.map_err(|_| TriggersUnknown::Unreadable)?;
        let kind = entry.file_type().map_err(|_| TriggersUnknown::Unreadable)?;
        let path = entry.path();
        let name = entry.file_name().to_string_lossy().into_owned();
        if kind.is_dir() {
            rollouts(&path, out)?;
        } else if name.starts_with("rollout-")
            && (name.ends_with(".jsonl") || name.ends_with(".jsonl.zst"))
        {
            out.push(path);
        }
    }
    Ok(())
}

/// The absolute `SKILL.md` path of each listed Codex skill, from the folders Codex lists skills
/// in (the same folders the loader reads), paired with the skill's listed name.
fn codex_skill_files(context: &Context, config: &Path, listed: &[String]) -> Vec<(String, String)> {
    let mut roots = vec![config.join("skills")];
    if let Some(home) = &context.home {
        roots.push(home.join(".agents/skills"));
    }
    let mut ancestor = context.root.clone();
    roots.push(ancestor.join(".agents/skills"));
    if let Ok(rel) = context.cwd.strip_prefix(&context.root) {
        for part in rel.components() {
            if let Component::Normal(part) = part {
                ancestor.push(part);
                roots.push(ancestor.join(".agents/skills"));
            }
        }
    }
    roots.push(context.root.join(".codex/skills"));
    let mut out = Vec::new();
    for root in roots {
        let Ok(entries) = fs::read_dir(&root) else {
            continue;
        };
        for entry in entries.flatten() {
            let folder = entry.file_name().to_string_lossy().into_owned();
            let file = entry.path().join("SKILL.md");
            if folder.starts_with('.') || !file.is_file() {
                continue;
            }
            let text = fs::read(&file)
                .map(|bytes| String::from_utf8_lossy(&bytes).into_owned())
                .unwrap_or_default();
            let name = skill_name(&text, &folder);
            if listed.contains(&name) {
                out.push((file.to_string_lossy().into_owned(), name));
            }
        }
    }
    out.sort();
    out.dedup();
    out
}

/// The name Codex lists a skill under: its front matter `name`, else its folder, capped and
/// limited to the characters the report allows.
fn skill_name(text: &str, folder: &str) -> String {
    let text = text.strip_prefix('\u{feff}').unwrap_or(text);
    let mut lines = text.lines();
    let mut name = None;
    if lines.next().map(str::trim_end) == Some("---") {
        for line in lines {
            if matches!(line.trim_end(), "---" | "...") {
                break;
            }
            if let Some(value) = line.strip_prefix("name:") {
                let value = value.trim();
                let value = value
                    .strip_prefix('"')
                    .and_then(|v| v.strip_suffix('"'))
                    .or_else(|| value.strip_prefix('\'').and_then(|v| v.strip_suffix('\'')))
                    .unwrap_or(value);
                name = Some(value.to_owned()).filter(|v| !v.is_empty());
            }
        }
    }
    let pick = |raw: &str| {
        let capped: String = raw.chars().take(CODEX_NAME_CHAR_CAP).collect();
        let cleaned: String = crate::clean(capped.trim())
            .chars()
            .filter(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | ':' | '-'))
            .collect();
        cleaned
            .chars()
            .next()
            .is_some_and(|c| c.is_ascii_alphanumeric())
            .then_some(cleaned)
    };
    name.as_deref()
        .and_then(pick)
        .or_else(|| pick(folder))
        .unwrap_or_else(|| "skill".to_owned())
}

/// True when `text` holds `path` as a whole path: not the tail of a longer path and not the
/// head of a longer file name.
fn holds_path(text: &str, path: &str) -> bool {
    let part =
        |c: Option<char>| c.is_some_and(|c| c.is_ascii_alphanumeric() || "._~/-".contains(c));
    text.match_indices(path).any(|(at, _)| {
        !part(text[..at].chars().next_back()) && !part(text[at + path.len()..].chars().next())
    })
}

/// Seconds since the epoch of an RFC 3339 time, by the parser the loops already use.
fn parse_time(text: &str) -> Option<u64> {
    openwiz_core::loops::t3::parse_rfc3339_instant(text)
        .and_then(|(secs, _)| u64::try_from(secs).ok())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parse_time_reads_utc_and_offsets() {
        assert_eq!(
            parse_time(&super::super::utc(1_796_212_800)),
            Some(1_796_212_800)
        );
        assert_eq!(
            parse_time("2026-12-01T10:00:00.123+01:00"),
            parse_time("2026-12-01T09:00:00Z")
        );
        assert_eq!(parse_time("yesterday"), None);
    }

    #[test]
    fn holds_path_needs_a_whole_path() {
        let p = "/h/.codex/skills/a/SKILL.md";
        assert!(holds_path(&format!("[\"sed\", \"{p}\"]"), p));
        assert!(holds_path(&format!("cat {p}\n"), p));
        assert!(!holds_path(&format!("/x{p}"), p));
        assert!(!holds_path(&format!("{p}.bak"), p));
    }
}
