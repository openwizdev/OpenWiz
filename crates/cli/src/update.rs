use std::collections::{BTreeMap, BTreeSet};
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::Arc;

use openwiz_core::messaging::sha256_hex;
use serde::Serialize;
use serde_json::Value;

use crate::{EXIT_OK, EXIT_READ_FAILED, EXIT_USAGE, UsageError, json_once};

pub const USAGE: &str = "  openwiz update --check [--json]\n";
pub const HELP: &str = "update --check [--json]
  Checks the latest published OpenWiz release without signing in, verifies its
  checksums, manifest, archive members and release record, and prints one
  report without changing anything on this machine.
";

const LATEST_RELEASE_URL: &str = "https://api.github.com/repos/openwizdev/OpenWiz/releases/latest";
const DOWNLOAD_BASE: &str = "https://github.com/openwizdev/OpenWiz/releases/download/";
const TARGETS: &[&str] = &[
    "aarch64-apple-darwin",
    "x86_64-apple-darwin",
    "x86_64-unknown-linux-gnu",
    "aarch64-unknown-linux-gnu",
];
const REQUIRED_ASSETS: &[&str] = &[
    "openwiz",
    "runtime/openwiz-build.txt",
    "runtime/install.py",
    "runtime/pull.py",
    "runtime/skills/setup/SKILL.md",
    "runtime/skills/grill/SKILL.md",
    "runtime/skills/to-tickets/SKILL.md",
    "runtime/skills/launch-fleet/SKILL.md",
    "runtime/skills/launch-fleet/scripts/fleet.sh",
    "runtime/setup/setup.py",
    "runtime/setup/store.py",
    "runtime/setup/github_login.py",
    "runtime/github-app/setup.py",
    "runtime/github-app/app.py",
    "runtime/github-app/manifest.json",
    "runtime/cloudroom/cloudroom.py",
    "runtime/setup/init.py",
];

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Parsed {
    Help { json: bool },
    Check { json: bool },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum FetchError {
    NotFound,
    Unavailable(String),
}

pub trait ReleaseSource: Send + Sync {
    fn fetch(&self, url: &str, max_bytes: usize) -> Result<Vec<u8>, FetchError>;
}

pub struct SystemReleaseSource;

impl ReleaseSource for SystemReleaseSource {
    fn fetch(&self, url: &str, max_bytes: usize) -> Result<Vec<u8>, FetchError> {
        if !url.starts_with(LATEST_RELEASE_URL) && !url.starts_with(DOWNLOAD_BASE) {
            return Err(FetchError::Unavailable(
                "unapproved release endpoint".to_owned(),
            ));
        }
        let script = concat!(
            "import http.client, sys, urllib.error, urllib.parse, urllib.request\n",
            "url, limit = sys.argv[1], int(sys.argv[2])\n",
            "HOSTS = ('api.github.com', 'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com')\n",
            "class R(urllib.request.HTTPRedirectHandler):\n",
            "    def redirect_request(self, req, fp, code, msg, headers, newurl):\n",
            "        p = urllib.parse.urlsplit(newurl)\n",
            "        if p.scheme != 'https' or p.hostname not in HOSTS or p.username or p.password:\n",
            "            raise urllib.error.URLError('unapproved redirect')\n",
            "        return super().redirect_request(req, fp, code, msg, headers, newurl)\n",
            "opener = urllib.request.build_opener(R())\n",
            "req = urllib.request.Request(url, headers={'User-Agent': 'OpenWiz-update-v1'})\n",
            "try:\n",
            "    with opener.open(req, timeout=60) as resp:\n",
            "        data = resp.read(limit + 1)\n",
            "except urllib.error.HTTPError as e:\n",
            "    sys.exit(44 if e.code == 404 else 1)\n",
            "except (http.client.HTTPException, OSError):\n",
            "    sys.exit(1)\n",
            "if len(data) > limit:\n",
            "    sys.exit(1)\n",
            "sys.stdout.buffer.write(data)\n",
        );
        let output = Command::new("/usr/bin/python3")
            .args(["-I", "-c", script, url, &max_bytes.to_string()])
            .env_clear()
            .stdin(Stdio::null())
            .output()
            .map_err(|e| FetchError::Unavailable(e.to_string()))?;
        match output.status.code() {
            Some(0) => Ok(output.stdout),
            Some(44) => Err(FetchError::NotFound),
            _ => Err(FetchError::Unavailable("release fetch failed".to_owned())),
        }
    }
}

pub struct Context {
    pub current: String,
    pub target: String,
    pub source: Arc<dyn ReleaseSource>,
}

impl Context {
    pub fn system() -> Self {
        let (current, target) = compiled_identity();
        Self {
            current,
            target,
            source: Arc::new(SystemReleaseSource),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Report {
    pub current: String,
    pub latest: Option<String>,
    pub verified: bool,
    pub reason: Option<String>,
    pub changelog_line: Option<String>,
}

#[derive(Clone, Debug)]
pub struct VerifiedRelease {
    pub version: String,
    pub source_sha: String,
    pub target: String,
    pub manifest_raw: Vec<u8>,
    pub manifest_sha256: String,
    pub archive_bytes: Vec<u8>,
}

pub fn parse(args: &[String]) -> Result<Parsed, UsageError> {
    let mut help = false;
    let mut check_flag = false;
    let mut json = false;
    for arg in args {
        match arg.as_str() {
            "--help" | "-h" if !help => help = true,
            "--check" if !check_flag => check_flag = true,
            "--json" if !json => json = true,
            _ => {
                return Err(UsageError(
                    "Expected openwiz update --check [--json]; see openwiz update --help."
                        .to_owned(),
                ));
            }
        }
    }
    if help {
        return if check_flag {
            Err(UsageError(
                "Expected openwiz update --check [--json]; see openwiz update --help.".to_owned(),
            ))
        } else {
            Ok(Parsed::Help { json })
        };
    }
    if !check_flag {
        return Err(UsageError(
            "Expected openwiz update --check [--json]; see openwiz update --help.".to_owned(),
        ));
    }
    Ok(Parsed::Check { json })
}

pub fn check(ctx: &Context) -> Report {
    verify_release(ctx).0
}

pub fn verify_release(ctx: &Context) -> (Report, Option<VerifiedRelease>) {
    let fail = |latest: Option<String>, reason: &str| {
        (
            Report {
                current: ctx.current.clone(),
                latest,
                verified: false,
                reason: Some(reason.to_owned()),
                changelog_line: None,
            },
            None,
        )
    };
    let Some(current_ver) = parse_version(&ctx.current) else {
        return fail(None, "release-unavailable");
    };
    if !TARGETS.contains(&ctx.target.as_str()) {
        return fail(None, "manifest-invalid");
    }
    let record_bytes = match ctx.source.fetch(LATEST_RELEASE_URL, 1024 * 1024) {
        Ok(bytes) => bytes,
        Err(FetchError::NotFound) => return fail(None, "release-record-missing"),
        Err(FetchError::Unavailable(_)) => return fail(None, "release-unavailable"),
    };
    let (latest_str, latest_ver, changelog_line) = match parse_release_record(&record_bytes) {
        Ok(parsed) => parsed,
        Err(candidate) => return fail(candidate, "release-record-invalid"),
    };
    let prefix = format!("{DOWNLOAD_BASE}v{latest_str}/");
    let manifest_name = format!("openwiz-{}.manifest.json", ctx.target);
    let sha_url = format!("{prefix}openwiz-{}.sha256", ctx.target);
    let sha_bytes = match ctx.source.fetch(&sha_url, 256) {
        Ok(bytes) => bytes,
        Err(FetchError::NotFound) => return fail(Some(latest_str), "checksum-invalid"),
        Err(FetchError::Unavailable(_)) => return fail(Some(latest_str), "release-unavailable"),
    };
    let Some(manifest_sha) = parse_single_sha256(&sha_bytes, &manifest_name) else {
        return fail(Some(latest_str), "checksum-invalid");
    };
    let manifest_url = format!("{prefix}{manifest_name}");
    let manifest_raw = match ctx.source.fetch(&manifest_url, 4 * 1024 * 1024) {
        Ok(bytes) => bytes,
        Err(FetchError::NotFound) => return fail(Some(latest_str), "manifest-invalid"),
        Err(FetchError::Unavailable(_)) => return fail(Some(latest_str), "release-unavailable"),
    };
    if sha256_hex(&manifest_raw) != manifest_sha {
        return fail(Some(latest_str), "checksum-invalid");
    }
    let Some(manifest) = validate_manifest(&manifest_raw, &latest_str, &ctx.target) else {
        return fail(Some(latest_str), "manifest-invalid");
    };
    let sums_bytes = match ctx
        .source
        .fetch(&format!("{prefix}SHA256SUMS"), 1024 * 1024)
    {
        Ok(bytes) => bytes,
        Err(FetchError::NotFound) => return fail(Some(latest_str), "checksum-invalid"),
        Err(FetchError::Unavailable(_)) => return fail(Some(latest_str), "release-unavailable"),
    };
    let Some(sums) = parse_sha256sums(&sums_bytes) else {
        return fail(Some(latest_str), "checksum-invalid");
    };
    let versioned_manifest = format!("openwiz-{latest_str}-{}.manifest.json", ctx.target);
    if sums.get(&versioned_manifest).map(String::as_str) != Some(manifest_sha.as_str())
        || sums.get(&manifest.archive).map(String::as_str) != Some(manifest.archive_sha256.as_str())
    {
        return fail(Some(latest_str), "checksum-invalid");
    }
    let archive_url = format!("{prefix}{}", manifest.archive);
    let archive_bytes = match ctx.source.fetch(&archive_url, manifest.archive_bytes) {
        Ok(bytes) => bytes,
        Err(FetchError::NotFound) => return fail(Some(latest_str), "checksum-invalid"),
        Err(FetchError::Unavailable(_)) => return fail(Some(latest_str), "release-unavailable"),
    };
    if archive_bytes.len() != manifest.archive_bytes
        || sha256_hex(&archive_bytes) != manifest.archive_sha256
    {
        return fail(Some(latest_str), "checksum-invalid");
    }
    if let Err(reason) = verify_archive_members(&archive_bytes, &manifest.assets) {
        return fail(Some(latest_str), reason);
    }
    let reason = if latest_ver > current_ver {
        None
    } else {
        Some("not-newer".to_owned())
    };
    let report = Report {
        current: ctx.current.clone(),
        latest: Some(latest_str.clone()),
        verified: true,
        reason,
        changelog_line: Some(changelog_line),
    };
    let verified = VerifiedRelease {
        version: latest_str,
        source_sha: manifest.source,
        target: ctx.target.clone(),
        manifest_raw,
        manifest_sha256: manifest_sha,
        archive_bytes,
    };
    (report, Some(verified))
}

pub fn run(args: &[String], ctx: &Context, out: &mut dyn Write, err: &mut dyn Write) -> i32 {
    let json_flag = args.iter().any(|a| a == "--json");
    let parsed = match parse(args) {
        Ok(parsed) => parsed,
        Err(UsageError(msg)) => {
            if json_flag {
                let doc = serde_json::json!({
                    "schema": "openwiz.cli-error.v1",
                    "command": "update",
                    "exit_code": EXIT_USAGE,
                    "error": { "kind": "usage", "message": msg }
                });
                if writeln!(out, "{doc}").is_err() {
                    return EXIT_READ_FAILED;
                }
            } else {
                let _ = writeln!(err, "openwiz: {msg}");
            }
            return EXIT_USAGE;
        }
    };
    match parsed {
        Parsed::Help { json } => {
            let text = crate::response::help(json, format!("{USAGE}\n{HELP}"));
            if out
                .write_all(text.as_bytes())
                .and_then(|()| out.flush())
                .is_ok()
            {
                EXIT_OK
            } else {
                EXIT_READ_FAILED
            }
        }
        Parsed::Check { json } => {
            let report = check(ctx);
            let write_res = if json {
                serde_json::to_string(&report)
                    .map_err(std::io::Error::other)
                    .and_then(|line| writeln!(out, "{line}"))
            } else {
                write_human(&report, out)
            };
            if write_res.and_then(|()| out.flush()).is_ok() {
                EXIT_OK
            } else {
                EXIT_READ_FAILED
            }
        }
    }
}

fn write_human(report: &Report, out: &mut dyn Write) -> std::io::Result<()> {
    if report.verified {
        let latest = report.latest.as_deref().unwrap_or("");
        if report.reason.is_none() {
            writeln!(
                out,
                "OpenWiz {latest} is available and verified (current: {}).",
                report.current
            )?;
            if let Some(line) = &report.changelog_line {
                writeln!(out, "Changelog: {line}")?;
            }
            writeln!(out, "Install it with: openwiz update --yes")?;
        } else {
            writeln!(
                out,
                "OpenWiz {} is up to date (latest verified: {latest}).",
                report.current
            )?;
        }
    } else {
        let reason = report.reason.as_deref().unwrap_or("release-unavailable");
        writeln!(
            out,
            "No verified update available (current: {}; reason: {reason}).",
            report.current
        )?;
    }
    Ok(())
}

fn compiled_identity() -> (String, String) {
    if let Some(raw) = option_env!("OPENWIZ_PRODUCT_IDENTITY")
        && let Ok(val) = serde_json::from_str::<Value>(raw)
        && let (Some(ver), Some(tgt)) = (val["version"].as_str(), val["target"].as_str())
        && parse_version(ver).is_some()
        && TARGETS.contains(&tgt)
    {
        return (ver.to_owned(), tgt.to_owned());
    }
    let current = env!("CARGO_PKG_VERSION")
        .split('-')
        .next()
        .unwrap_or("0.0.1")
        .to_owned();
    let target = match (std::env::consts::OS, std::env::consts::ARCH) {
        ("macos", "aarch64") => "aarch64-apple-darwin",
        ("macos", "x86_64") => "x86_64-apple-darwin",
        ("linux", "aarch64") => "aarch64-unknown-linux-gnu",
        _ => "x86_64-unknown-linux-gnu",
    }
    .to_owned();
    (current, target)
}

fn parse_version(v: &str) -> Option<(u64, u64)> {
    let mut parts = v.split('.');
    let ("0", Some(minor), Some(patch), None) =
        (parts.next()?, parts.next(), parts.next(), parts.next())
    else {
        return None;
    };
    let component = |s: &str| -> Option<u64> {
        if s.is_empty()
            || !s.bytes().all(|b| b.is_ascii_digit())
            || (s.len() > 1 && s.starts_with('0'))
        {
            return None;
        }
        s.parse().ok()
    };
    Some((component(minor)?, component(patch)?))
}

fn parse_release_record(bytes: &[u8]) -> Result<(String, (u64, u64), String), Option<String>> {
    let val = json_once::parse(bytes, false).map_err(|_| None)?;
    let obj = val.as_object().ok_or(None)?;
    let tag = obj.get("tag_name").and_then(Value::as_str).ok_or(None)?;
    let version = tag.strip_prefix('v').ok_or(None)?;
    let parsed_ver = parse_version(version).ok_or(None)?;
    let candidate = Some(version.to_owned());
    if obj.get("draft").and_then(Value::as_bool) != Some(false)
        || obj.get("prerelease").and_then(Value::as_bool) != Some(false)
    {
        return Err(candidate);
    }
    let body = obj
        .get("body")
        .and_then(Value::as_str)
        .ok_or_else(|| candidate.clone())?;
    let line = extract_changelog_line(body).ok_or_else(|| candidate.clone())?;
    Ok((version.to_owned(), parsed_ver, line))
}

fn extract_changelog_line(body: &str) -> Option<String> {
    for raw_line in body.lines() {
        let trimmed = raw_line.trim();
        if trimmed.is_empty()
            || trimmed.starts_with('#')
            || trimmed.chars().all(|c| c == '-' || c == '*' || c == '_')
        {
            continue;
        }
        let stripped = strip_list_marker(trimmed).trim();
        if stripped.is_empty() {
            continue;
        }
        let clean: String = stripped
            .chars()
            .filter(|c| !matches!(c, '\r' | '\n' | '\u{0085}' | '\u{2028}' | '\u{2029}'))
            .collect();
        let sentence = first_sentence(clean.trim());
        if !sentence.is_empty() {
            return Some(sentence.to_owned());
        }
    }
    None
}

fn strip_list_marker(line: &str) -> &str {
    for prefix in ["- ", "* ", "+ "] {
        if let Some(rest) = line.strip_prefix(prefix) {
            return rest;
        }
    }
    let digits = line.bytes().take_while(|b| b.is_ascii_digit()).count();
    if digits > 0 {
        let rest = &line[digits..];
        if let Some(after) = rest.strip_prefix(". ").or_else(|| rest.strip_prefix(") ")) {
            return after;
        }
    }
    line
}

fn first_sentence(line: &str) -> &str {
    let bytes = line.as_bytes();
    for (idx, &b) in bytes.iter().enumerate() {
        if matches!(b, b'.' | b'!' | b'?')
            && bytes.get(idx + 1).is_none_or(|n| n.is_ascii_whitespace())
        {
            return line[..=idx].trim();
        }
    }
    line.trim()
}

fn is_hex(s: &str, len: usize) -> bool {
    s.len() == len && s.bytes().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

fn parse_single_sha256(bytes: &[u8], expected_name: &str) -> Option<String> {
    let text = std::str::from_utf8(bytes).ok()?;
    let line = text.strip_suffix('\n')?;
    if line.contains('\n') || line.contains('\r') {
        return None;
    }
    let (digest, name) = line.split_once("  ")?;
    (is_hex(digest, 64) && name == expected_name).then(|| digest.to_owned())
}

fn parse_sha256sums(bytes: &[u8]) -> Option<BTreeMap<String, String>> {
    let text = std::str::from_utf8(bytes).ok()?;
    if text.is_empty() || !text.ends_with('\n') {
        return None;
    }
    let mut map = BTreeMap::new();
    for line in text.lines() {
        let (digest, name) = line.split_once("  ")?;
        if !is_hex(digest, 64)
            || name.is_empty()
            || !name
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
            || map.insert(name.to_owned(), digest.to_owned()).is_some()
        {
            return None;
        }
    }
    Some(map)
}

#[derive(Clone, Debug, Serialize)]
struct AssetEntry {
    path: String,
    sha256: String,
    bytes: usize,
    mode: String,
}

struct ParsedManifest {
    source: String,
    archive: String,
    archive_sha256: String,
    archive_bytes: usize,
    assets: Vec<AssetEntry>,
}

fn is_safe_asset_path(path: &str) -> bool {
    !path.is_empty()
        && !path.starts_with('/')
        && path
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'+' | b'.' | b'/' | b'-'))
        && path
            .split('/')
            .all(|p| !p.is_empty() && p != "." && p != ".." && !p.starts_with('.'))
        && (path == "openwiz" || path.starts_with("runtime/"))
}

fn expected_mode(path: &str) -> &'static str {
    if path == "openwiz" || path.ends_with(".sh") || is_adapter_driver(path) {
        "0700"
    } else {
        "0600"
    }
}

fn is_adapter_driver(path: &str) -> bool {
    let Some(rest) = path.strip_prefix("runtime/adapters/") else {
        return false;
    };
    let Some(folder) = rest.strip_suffix("/driver") else {
        return false;
    };
    !folder.is_empty()
        && folder
            .bytes()
            .all(|b| matches!(b, b'a'..=b'z' | b'0'..=b'9' | b'-'))
}

/// `tools/install/install`'s `ARCHIVE_NAME`:
/// `openwiz-0\.[0-9]+\.[0-9]+-[a-z0-9_]+-[a-z0-9_-]+\.tar\.gz`.
fn is_archive_name(name: &str) -> bool {
    let Some(rest) = name
        .strip_prefix("openwiz-0.")
        .and_then(|r| r.strip_suffix(".tar.gz"))
    else {
        return false;
    };
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    let Some((minor, rest)) = rest.split_once('.') else {
        return false;
    };
    let Some((patch, rest)) = rest.split_once('-') else {
        return false;
    };
    let Some((arch, platform)) = rest.split_once('-') else {
        return false;
    };
    let word = |b: u8| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_';
    digits(minor)
        && digits(patch)
        && !arch.is_empty()
        && arch.bytes().all(word)
        && !platform.is_empty()
        && platform.bytes().all(|b| word(b) || b == b'-')
}

fn validate_manifest(
    raw: &[u8],
    expected_version: &str,
    expected_target: &str,
) -> Option<ParsedManifest> {
    let val = json_once::parse(raw, true).ok()?;
    let obj = val.as_object()?;
    const KEYS: [&str; 9] = [
        "schema",
        "version",
        "source",
        "target",
        "setup_api",
        "archive",
        "archive_sha256",
        "archive_bytes",
        "assets",
    ];
    if obj.len() != KEYS.len() || !KEYS.iter().all(|k| obj.contains_key(*k)) {
        return None;
    }
    if obj["schema"].as_str()? != "openwiz.install.v1"
        || obj["version"].as_str()? != expected_version
        || obj["target"].as_str()? != expected_target
        || obj["setup_api"].as_u64()? != 1
    {
        return None;
    }
    let source = obj["source"].as_str()?;
    let archive = obj["archive"].as_str()?;
    let archive_sha256 = obj["archive_sha256"].as_str()?;
    let archive_bytes = usize::try_from(obj["archive_bytes"].as_u64()?).ok()?;
    if !is_hex(source, 40)
        || !is_archive_name(archive)
        || !is_hex(archive_sha256, 64)
        || archive_bytes == 0
    {
        return None;
    }
    let items = obj["assets"].as_array()?;
    if items.is_empty() {
        return None;
    }
    let mut seen: BTreeSet<String> = BTreeSet::new();
    let mut assets = Vec::with_capacity(items.len());
    for item in items {
        let entry = item.as_object()?;
        if entry.len() != 4 {
            return None;
        }
        let path = entry.get("path")?.as_str()?;
        let sha = entry.get("sha256")?.as_str()?;
        let bytes = usize::try_from(entry.get("bytes")?.as_u64()?).ok()?;
        let mode = entry.get("mode")?.as_str()?;
        if !is_safe_asset_path(path)
            || !is_hex(sha, 64)
            || mode != expected_mode(path)
            || seen.contains(path)
            || seen
                .iter()
                .any(|p| path.starts_with(&format!("{p}/")) || p.starts_with(&format!("{path}/")))
        {
            return None;
        }
        seen.insert(path.to_owned());
        assets.push(AssetEntry {
            path: path.to_owned(),
            sha256: sha.to_owned(),
            bytes,
            mode: mode.to_owned(),
        });
    }
    if !REQUIRED_ASSETS.iter().all(|req| seen.contains(*req)) {
        return None;
    }
    let identity = format!("openwiz.package.v1\n{expected_version}\n{source}\n{expected_target}\n");
    let build_txt = assets
        .iter()
        .find(|a| a.path == "runtime/openwiz-build.txt")?;
    if build_txt.bytes != identity.len() || build_txt.sha256 != sha256_hex(identity.as_bytes()) {
        return None;
    }
    Some(ParsedManifest {
        source: source.to_owned(),
        archive: archive.to_owned(),
        archive_sha256: archive_sha256.to_owned(),
        archive_bytes,
        assets,
    })
}

fn verify_archive_members(archive_bytes: &[u8], assets: &[AssetEntry]) -> Result<(), &'static str> {
    let assets_json = serde_json::to_string(assets).map_err(|_| "release-unavailable")?;
    let script = concat!(
        "import hashlib, io, json, sys, tarfile\n",
        "assets = {a['path']: a for a in json.loads(sys.argv[1])}\n",
        "raw = sys.stdin.buffer.read()\n",
        "try:\n",
        "    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as tar:\n",
        "        seen = set()\n",
        "        for m in tar:\n",
        "            if len(seen) >= len(assets) or not m.isfile() or m.pax_headers:\n",
        "                sys.exit(10)\n",
        "            if m.name in seen or m.name not in assets:\n",
        "                sys.exit(10)\n",
        "            item = assets[m.name]\n",
        "            if m.size != item['bytes'] or m.mode != int(item['mode'], 8):\n",
        "                sys.exit(10)\n",
        "            seen.add(m.name)\n",
        "            stream = tar.extractfile(m)\n",
        "            if stream is None:\n",
        "                sys.exit(10)\n",
        "            h = hashlib.sha256()\n",
        "            for chunk in iter(lambda: stream.read(1024 * 1024), b''):\n",
        "                h.update(chunk)\n",
        "            if h.hexdigest() != item['sha256']:\n",
        "                sys.exit(11)\n",
        "        if seen != set(assets):\n",
        "            sys.exit(10)\n",
        "except (tarfile.TarError, EOFError, OSError):\n",
        "    sys.exit(10)\n",
    );
    let mut child = Command::new("/usr/bin/python3")
        .args(["-I", "-c", script, &assets_json])
        .env_clear()
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|_| "release-unavailable")?;
    if let Some(mut stdin) = child.stdin.take() {
        let _ = stdin.write_all(archive_bytes);
    }
    let status = child.wait().map_err(|_| "release-unavailable")?;
    match status.code() {
        Some(0) => Ok(()),
        Some(10) => Err("manifest-invalid"),
        Some(11) => Err("checksum-invalid"),
        _ => Err("release-unavailable"),
    }
}
