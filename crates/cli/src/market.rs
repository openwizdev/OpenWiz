use std::collections::HashSet;
use std::ffi::OsString;
use std::io::Write;
use std::os::unix::fs::PermissionsExt;

use openwiz_core::json_once;
use serde::Serialize;
use serde_json::Value;

use crate::{EXIT_OK, EXIT_READ_FAILED, EXIT_USAGE, UsageError, response};

mod install;

pub const INDEX_URL: &str = "https://openwiz.dev/market/registry.json";
pub const READ_TIMEOUT_SECS: u64 = 60;
pub const SCHEMA_ID: &str = "openwiz.market.v1";

pub const USAGE: &str =
    "  openwiz market search <need> [--json]\n  openwiz market install <id> [--yes]\n";
pub const HELP: &str = "market search <need> [--json]
  Searches the public OpenWiz market index at
  https://openwiz.dev/market/registry.json for tools, skills and drivers that
  match <need>. Makes one HTTPS read capped at 60 seconds with no credentials.
  Verified listings always rank before listed ones, and listed items are never
  shown as installable. Checks read-only local fit per hit: whether its command
  is on PATH and, for GitHub-backed listings, one read-only gh auth status
  probe with no token output when no plaintext gh hosts.yml file is present on
  disk (otherwise github_signed_in reports unknown without opening credentials).
  A read timeout reports unknown, never zero results. --json prints
  openwiz.market.v1.
market install <id> [--yes]
  Preview one listing and its files without writing. --yes installs a verified
  bundled skill or starts the verified driver fetcher, which may ask for
  terminal confirmation. Successful installs record a local receipt.
";
pub const EXIT_CODES: &str = "  0  market install: preview or installation complete\n  1  market install: listing refused, read or installation failed\n  0  market search: index read and search report printed
  1  market search: index read timed out or failed (state unknown), or output failed
";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SearchArgs {
    pub need: String,
    pub json: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Parsed {
    Help { json: bool },
    Search(SearchArgs),
    Install { id: String, yes: bool },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum ListingStatus {
    Verified,
    Listed,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum FitState {
    Yes,
    No,
    NotApplicable,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub enum GithubAuth {
    Yes,
    No,
    Unknown,
    NotApplicable,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MarketIndex {
    pub contract: String,
    pub commit: String,
    pub listings: Vec<MarketListing>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct MarketListing {
    pub id: String,
    pub name: String,
    pub summary: String,
    pub tags: Vec<String>,
    pub url: String,
    pub plugs_into: Vec<String>,
    pub publisher: String,
    pub stage: String,
    pub status: ListingStatus,
    pub command: Option<String>,
    pub category: Option<String>,
    details: Value,
    pub has_proof: bool,
    pub has_package: bool,
    pub package_driver: Option<String>,
    pub package_repository: Option<String>,
    pub key_host: Option<String>,
    pub github_backed: bool,
}

impl MarketListing {
    pub fn installable(&self) -> bool {
        matches!(self.status, ListingStatus::Verified)
            && self.stage == "available"
            && (self.has_proof || self.has_package)
    }

    pub fn probe_command(&self) -> Option<&str> {
        if let Some(cmd) = self.command.as_deref() {
            return Some(cmd);
        }
        if let Some(mapped) = known_program(&self.id) {
            return mapped;
        }
        if let Some(driver) = self.package_driver.as_deref()
            && is_safe_command_name(driver)
        {
            return Some(driver);
        }
        if self.tags.iter().any(|t| {
            matches!(
                t.as_str(),
                "tool" | "harness" | "driver" | "mcp-server" | "cli"
            )
        }) && is_safe_command_name(&self.id)
        {
            return Some(self.id.as_str());
        }
        None
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum IndexError {
    TimedOut,
    ReadFailed(String),
    Malformed(String),
}

impl IndexError {
    pub fn reason(&self) -> &str {
        match self {
            Self::TimedOut => "market index read timed out after 60 seconds",
            Self::ReadFailed(reason) | Self::Malformed(reason) => reason.as_str(),
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct LocalFit {
    pub command: Option<String>,
    pub on_path: FitState,
    pub github_backed: bool,
    pub github_signed_in: GithubAuth,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct SearchHit {
    pub id: String,
    pub name: String,
    pub summary: String,
    pub tags: Vec<String>,
    pub url: String,
    pub plugs_into: Vec<String>,
    pub publisher: String,
    pub stage: String,
    pub status: ListingStatus,
    pub installable: bool,
    pub local_fit: LocalFit,
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct SearchReport {
    pub schema: &'static str,
    pub need: String,
    pub source: &'static str,
    pub state: &'static str,
    pub reason: Option<String>,
    pub hits: Option<Vec<SearchHit>>,
}

impl SearchReport {
    pub fn complete(need: String, hits: Vec<SearchHit>) -> Self {
        Self {
            schema: SCHEMA_ID,
            need,
            source: INDEX_URL,
            state: "complete",
            reason: None,
            hits: Some(hits),
        }
    }

    pub fn unknown(need: String, reason: impl Into<String>) -> Self {
        Self {
            schema: SCHEMA_ID,
            need,
            source: INDEX_URL,
            state: "unknown",
            reason: Some(reason.into()),
            hits: None,
        }
    }
}

pub trait IndexSource {
    fn fetch_index(&self) -> Result<Vec<u8>, IndexError>;
}

pub trait LocalProbe {
    fn command_on_path(&self, command: &str) -> bool;
    fn github_signed_in(&self) -> GithubAuth;
}

pub struct CurlIndexSource;

impl IndexSource for CurlIndexSource {
    fn fetch_index(&self) -> Result<Vec<u8>, IndexError> {
        let output = fetch_registry_curl().map_err(|_| {
            IndexError::ReadFailed(
                "market index reader (/usr/bin/curl) could not be started".to_owned(),
            )
        })?;
        if output.status.success() {
            return Ok(output.stdout);
        }
        if output.status.code() == Some(28) {
            return Err(IndexError::TimedOut);
        }
        Err(IndexError::ReadFailed(
            "market index read failed".to_owned(),
        ))
    }
}

pub fn command_on_path_in(command: &str, path: &std::ffi::OsStr) -> bool {
    if !is_safe_command_name(command) {
        return false;
    }
    std::env::split_paths(path).any(|dir| {
        let candidate = dir.join(command);
        std::fs::metadata(&candidate)
            .is_ok_and(|meta| meta.is_file() && (meta.permissions().mode() & 0o111) != 0)
    })
}

pub struct SystemProbe;

impl LocalProbe for SystemProbe {
    fn command_on_path(&self, command: &str) -> bool {
        let Some(path) = std::env::var_os("PATH") else {
            return false;
        };
        command_on_path_in(command, &path)
    }

    fn github_signed_in(&self) -> GithubAuth {
        if gh_hosts_file_may_exist() {
            return GithubAuth::Unknown;
        }
        match probe_gh_auth_status() {
            Ok(status) if status.success() => GithubAuth::Yes,
            Ok(_) => GithubAuth::No,
            Err(_) => GithubAuth::Unknown,
        }
    }
}

fn gh_hosts_file_may_exist() -> bool {
    let mut candidates = Vec::new();
    for (name, suffix) in [
        ("GH_CONFIG_DIR", &["hosts.yml"][..]),
        ("XDG_CONFIG_HOME", &["gh", "hosts.yml"][..]),
        ("HOME", &[".config", "gh", "hosts.yml"][..]),
    ] {
        if let Some(base) = std::env::var_os(name)
            && !base.is_empty()
        {
            let mut path = std::path::PathBuf::from(base);
            if !path.is_absolute() {
                return true;
            }
            for part in suffix {
                path.push(part);
            }
            candidates.push(path);
        }
    }
    if candidates.is_empty() {
        return true;
    }
    candidates.iter().any(|path| {
        !matches!(
            std::fs::symlink_metadata(path),
            Err(err) if err.kind() == std::io::ErrorKind::NotFound
        )
    })
}

fn fetch_registry_curl() -> std::io::Result<std::process::Output> {
    let mut command = std::process::Command::new("/usr/bin/curl");
    command
        .args([
            "--disable",
            "--silent",
            "--show-error",
            "--fail",
            "--max-time",
            "60",
            "--proto",
            "=https",
            "--max-redirs",
            "0",
            "--no-progress-meter",
            "https://openwiz.dev/market/registry.json",
        ])
        .env_clear()
        .stdin(std::process::Stdio::null())
        .output()
}

fn probe_gh_auth_status() -> std::io::Result<std::process::ExitStatus> {
    let mut command = std::process::Command::new("gh");
    command.args(["auth", "status"]).env_clear();
    for name in ["PATH", "HOME", "XDG_CONFIG_HOME", "GH_CONFIG_DIR"] {
        if let Some(value) = std::env::var_os(name) {
            command.env(name, value);
        }
    }
    command
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .status()
}

pub fn parse(args: &[OsString]) -> Result<Parsed, UsageError> {
    let usage = |why: &str| Err(UsageError(format!("market search: {why}")));
    let mut words = Vec::with_capacity(args.len());
    for arg in args {
        let Some(text) = arg.to_str() else {
            return usage("arguments must be UTF-8");
        };
        words.push(text);
    }
    let has_help = words.iter().any(|w| *w == "--help" || *w == "-h");
    if has_help {
        let json = words.contains(&"--json");
        return Ok(Parsed::Help { json });
    }
    let Some((first, rest)) = words.split_first() else {
        return usage("expected search or install");
    };
    if *first == "install" {
        return match rest {
            [id] if is_valid_id(id) => Ok(Parsed::Install {
                id: id.to_string(),
                yes: false,
            }),
            [id, "--yes"] | ["--yes", id] if is_valid_id(id) => Ok(Parsed::Install {
                id: id.to_string(),
                yes: true,
            }),
            _ => Err(UsageError("expected market install <id> [--yes]".into())),
        };
    }
    if *first != "search" {
        return usage("expected search or install");
    }
    let mut json = false;
    let mut need: Option<String> = None;
    let mut end_opts = false;
    for &word in rest {
        if !end_opts && word == "--" {
            end_opts = true;
            continue;
        }
        if !end_opts && word == "--json" {
            if json {
                return usage("--json is given once");
            }
            json = true;
            continue;
        }
        if !end_opts && word.starts_with('-') {
            return usage("unknown option");
        }
        if need.is_some() {
            return usage("expected one <need> argument");
        }
        need = Some(word.to_owned());
    }
    let Some(need) = need else {
        return usage("a search <need> is required");
    };
    if need.bytes().any(|b| b < 0x20 || b == 0x7f) {
        return usage("<need> must not contain control characters");
    }
    let trimmed = need.trim();
    if trimmed.is_empty() || tokenize(trimmed).is_empty() {
        return usage("<need> must be non-blank text");
    }
    Ok(Parsed::Search(SearchArgs {
        need: trimmed.to_owned(),
        json,
    }))
}

pub fn read_index(source: &dyn IndexSource) -> Result<MarketIndex, IndexError> {
    let bytes = source.fetch_index()?;
    parse_index(&bytes)
}

pub fn parse_index(bytes: &[u8]) -> Result<MarketIndex, IndexError> {
    let bad = |why: &str| IndexError::Malformed(format!("market index invalid: {why}"));
    let root: Value = json_once::parse(bytes, false).map_err(|_| bad("malformed JSON"))?;
    let Some(obj) = root.as_object() else {
        return Err(bad("expected JSON object"));
    };
    let contract = req_str(obj, "contract").map_err(bad)?;
    if contract != "listing.v1" {
        return Err(bad("unsupported contract version"));
    }
    let commit = req_str(obj, "commit").map_err(bad)?;
    if !is_hex40(commit) {
        return Err(bad("invalid commit hash"));
    }
    let Some(items) = obj.get("listings").and_then(Value::as_array) else {
        return Err(bad("missing listings array"));
    };
    let mut seen_ids = HashSet::with_capacity(items.len());
    let mut listings = Vec::with_capacity(items.len());
    for item in items {
        let listing = parse_listing(item).map_err(bad)?;
        if !seen_ids.insert(listing.id.clone()) {
            return Err(bad("duplicate listing id"));
        }
        listings.push(listing);
    }
    Ok(MarketIndex {
        contract: contract.to_owned(),
        commit: commit.to_owned(),
        listings,
    })
}

fn parse_listing(value: &Value) -> Result<MarketListing, &'static str> {
    let obj = value.as_object().ok_or("listing must be an object")?;
    let id = req_str(obj, "id")?;
    if !is_valid_id(id) {
        return Err("invalid listing id");
    }
    let name = req_str(obj, "name")?;
    let summary = req_str(obj, "summary")?;
    let url = req_str(obj, "url")?;
    let publisher = req_str(obj, "publisher")?;
    let stage = req_str(obj, "stage")?;
    if !matches!(stage, "available" | "being-built") {
        return Err("invalid listing stage");
    }
    let status = match req_str(obj, "status")? {
        "verified" => ListingStatus::Verified,
        "listed" => ListingStatus::Listed,
        _ => return Err("unsupported listing status"),
    };
    let tags = req_unique_str_array(obj, "tags")?;
    let plugs_into = req_str_or_str_array(obj, "plugs_into")?;

    let command = match obj.get("command") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if is_safe_command_name(s) => Some(s.clone()),
        Some(_) => return Err("invalid listing command"),
    };
    let category = match obj.get("category") {
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.clone()),
        Some(_) => return Err("invalid listing category"),
    };
    let key_host = match obj.get("key_host") {
        Some(Value::Object(host)) => Some(
            host.get("origin")
                .and_then(Value::as_str)
                .filter(|s| s.starts_with("https://"))
                .ok_or("invalid listing key_host origin")?
                .to_owned(),
        ),
        None | Some(Value::Null) => None,
        Some(Value::String(s)) if !s.trim().is_empty() => Some(s.clone()),
        Some(_) => return Err("invalid listing key_host"),
    };

    let proof_obj = match obj.get("proof") {
        None | Some(Value::Null) => None,
        Some(Value::Object(map)) => Some(map),
        Some(_) => return Err("invalid listing proof"),
    };
    let proof_is_github = proof_obj.is_some_and(proof_has_github_url);

    let package_obj = match obj.get("package") {
        None | Some(Value::Null) => None,
        Some(Value::Object(map)) => Some(map),
        Some(_) => return Err("invalid listing package"),
    };
    let package_driver = package_obj
        .and_then(|p| p.get("driver"))
        .and_then(Value::as_str)
        .map(str::to_owned);
    let package_repository = package_obj
        .and_then(|p| p.get("repository"))
        .and_then(Value::as_str)
        .map(str::to_owned);

    let github_backed = is_github_url(url)
        || package_repository.is_some()
        || proof_is_github
        || key_host
            .as_deref()
            .is_some_and(|h| h.eq_ignore_ascii_case("github.com"))
        || tags.iter().any(|t| t.eq_ignore_ascii_case("github"))
        || plugs_into.iter().any(|p| p.eq_ignore_ascii_case("github"));

    Ok(MarketListing {
        id: id.to_owned(),
        name: name.to_owned(),
        summary: summary.to_owned(),
        tags,
        url: url.to_owned(),
        plugs_into,
        publisher: publisher.to_owned(),
        stage: stage.to_owned(),
        status,
        command,
        category,
        details: value.clone(),
        has_proof: proof_obj.is_some(),
        has_package: package_obj.is_some(),
        package_driver,
        package_repository,
        key_host,
        github_backed,
    })
}

pub fn search_index(need: &str, index: &MarketIndex, probe: &dyn LocalProbe) -> SearchReport {
    let tokens = tokenize(need);
    let phrase = need.trim().to_ascii_lowercase();
    let mut matched: Vec<(u32, &MarketListing)> = index
        .listings
        .iter()
        .filter_map(|listing| {
            score_listing(listing, &phrase, &tokens).map(|score| (score, listing))
        })
        .collect();

    matched.sort_by(|(score_a, a), (score_b, b)| {
        let tier_a = match a.status {
            ListingStatus::Verified => 0u8,
            ListingStatus::Listed => 1u8,
        };
        let tier_b = match b.status {
            ListingStatus::Verified => 0u8,
            ListingStatus::Listed => 1u8,
        };
        tier_a
            .cmp(&tier_b)
            .then_with(|| score_b.cmp(score_a))
            .then_with(|| a.id.cmp(&b.id))
    });

    let mut gh_cached: Option<GithubAuth> = None;
    let hits = matched
        .into_iter()
        .map(|(_, listing)| {
            let cmd = listing.probe_command().map(str::to_owned);
            let on_path = match cmd.as_deref() {
                Some(name) => {
                    if probe.command_on_path(name) {
                        FitState::Yes
                    } else {
                        FitState::No
                    }
                }
                None => FitState::NotApplicable,
            };
            let github_signed_in = if listing.github_backed {
                *gh_cached.get_or_insert_with(|| match probe.github_signed_in() {
                    GithubAuth::NotApplicable => GithubAuth::Unknown,
                    other => other,
                })
            } else {
                GithubAuth::NotApplicable
            };
            SearchHit {
                id: listing.id.clone(),
                name: listing.name.clone(),
                summary: listing.summary.clone(),
                tags: listing.tags.clone(),
                url: listing.url.clone(),
                plugs_into: listing.plugs_into.clone(),
                publisher: listing.publisher.clone(),
                stage: listing.stage.clone(),
                status: listing.status,
                installable: listing.installable(),
                local_fit: LocalFit {
                    command: cmd,
                    on_path,
                    github_backed: listing.github_backed,
                    github_signed_in,
                },
            }
        })
        .collect();

    SearchReport::complete(need.to_owned(), hits)
}

pub fn run(args: &[OsString], stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    run_with(args, &CurlIndexSource, &SystemProbe, stdout, stderr)
}

pub fn run_with(
    args: &[OsString],
    source: &dyn IndexSource,
    probe: &dyn LocalProbe,
    stdout: &mut dyn Write,
    stderr: &mut dyn Write,
) -> i32 {
    let search = match parse(args) {
        Ok(Parsed::Help { json }) => {
            let text = response::help(json, HELP.to_owned());
            return write_output(stdout, stderr, &text, EXIT_OK);
        }
        Ok(Parsed::Search(search)) => search,
        Ok(Parsed::Install { id, yes }) => {
            return match install::run(source, &id, yes, stdout) {
                Ok(()) => EXIT_OK,
                Err(reason) => {
                    let _ = writeln!(stderr, "openwiz: market install: {reason}");
                    EXIT_READ_FAILED
                }
            };
        }
        Err(UsageError(message)) => {
            let _ = writeln!(stderr, "openwiz: {message} (see openwiz --help)");
            return EXIT_USAGE;
        }
    };

    let (report, exit_code) = match read_index(source) {
        Ok(index) => (search_index(&search.need, &index, probe), EXIT_OK),
        Err(err) => (
            SearchReport::unknown(search.need.clone(), err.reason()),
            EXIT_READ_FAILED,
        ),
    };

    let rendered = if search.json {
        match serde_json::to_string(&report) {
            Ok(mut body) => {
                body.push('\n');
                body
            }
            Err(_) => {
                let _ = writeln!(stderr, "openwiz: market search: could not serialize output");
                return EXIT_READ_FAILED;
            }
        }
    } else {
        render_text(&report)
    };

    write_output(stdout, stderr, &rendered, exit_code)
}

fn render_text(report: &SearchReport) -> String {
    if report.state != "complete" {
        let reason = report.reason.as_deref().unwrap_or("unknown error");
        return format!("market search \"{}\": unknown ({reason})\n", report.need);
    }
    let hits = report.hits.as_deref().unwrap_or(&[]);
    let mut out = format!(
        "market search \"{}\" ({} {}, source: {})\n",
        report.need,
        hits.len(),
        if hits.len() == 1 { "hit" } else { "hits" },
        report.source
    );
    if hits.is_empty() {
        out.push_str("No matching listings found.\n");
        return out;
    }
    for (idx, hit) in hits.iter().enumerate() {
        let status = match hit.status {
            ListingStatus::Verified => "verified",
            ListingStatus::Listed => "listed",
        };
        let install_tag = if hit.installable {
            "installable"
        } else {
            "not installable"
        };
        let path_fit = match (&hit.local_fit.command, hit.local_fit.on_path) {
            (Some(cmd), FitState::Yes) => format!("command={cmd} on_path=yes"),
            (Some(cmd), FitState::No) => format!("command={cmd} on_path=no"),
            _ => "command=not_applicable".to_owned(),
        };
        let gh_fit = match hit.local_fit.github_signed_in {
            GithubAuth::Yes => "yes",
            GithubAuth::No => "no",
            GithubAuth::Unknown => "unknown",
            GithubAuth::NotApplicable => "not_applicable",
        };
        out.push_str(&format!(
            "{}. [{status}] {} ({install_tag}) — {}\n   {}\n   tags: {} | fit: {path_fit}, github_auth={gh_fit}\n",
            idx + 1,
            hit.id,
            hit.name,
            hit.summary,
            hit.tags.join(", ")
        ));
    }
    out
}

fn write_output(stdout: &mut dyn Write, stderr: &mut dyn Write, text: &str, code: i32) -> i32 {
    if stdout
        .write_all(text.as_bytes())
        .and_then(|()| stdout.flush())
        .is_err()
    {
        let _ = writeln!(stderr, "openwiz: market search: could not write output");
        return EXIT_READ_FAILED;
    }
    code
}

fn score_listing(listing: &MarketListing, phrase: &str, tokens: &[String]) -> Option<u32> {
    let id = listing.id.to_ascii_lowercase();
    let name = listing.name.to_ascii_lowercase();
    let summary = listing.summary.to_ascii_lowercase();
    let publisher = listing.publisher.to_ascii_lowercase();
    let tags: Vec<String> = listing
        .tags
        .iter()
        .map(|t| t.to_ascii_lowercase())
        .collect();
    let plugs: Vec<String> = listing
        .plugs_into
        .iter()
        .map(|p| p.to_ascii_lowercase())
        .collect();
    let category = listing
        .category
        .as_deref()
        .map(str::to_ascii_lowercase)
        .unwrap_or_default();
    let command = listing
        .command
        .as_deref()
        .map(str::to_ascii_lowercase)
        .unwrap_or_default();

    let mut score = 0u32;
    for token in tokens {
        let in_id = id.contains(token);
        let in_tag = tags.iter().any(|t| t.contains(token));
        let in_name = name.contains(token);
        let in_plug = plugs.iter().any(|p| p.contains(token));
        let in_cat = category.contains(token);
        let in_cmd = command.contains(token);
        let in_summary = summary.contains(token);
        let in_pub = publisher.contains(token);
        if !(in_id || in_tag || in_name || in_plug || in_cat || in_cmd || in_summary || in_pub) {
            return None;
        }
        if in_id || in_tag || in_cmd {
            score += 15;
        }
        if in_name {
            score += 10;
        }
        if in_plug || in_cat {
            score += 6;
        }
        if in_summary || in_pub {
            score += 4;
        }
    }
    if id == phrase {
        score += 100;
    }
    if name == phrase || tags.iter().any(|t| t == phrase) {
        score += 50;
    }
    if name.contains(phrase) || summary.contains(phrase) {
        score += 25;
    }
    Some(score)
}

fn tokenize(text: &str) -> Vec<String> {
    text.split(|c: char| !c.is_alphanumeric())
        .filter(|part| !part.is_empty())
        .map(str::to_ascii_lowercase)
        .collect()
}

fn req_str<'a>(
    obj: &'a serde_json::Map<String, Value>,
    key: &str,
) -> Result<&'a str, &'static str> {
    let val = obj
        .get(key)
        .and_then(Value::as_str)
        .ok_or("missing required string field")?;
    if val.trim().is_empty() {
        return Err("empty required string field");
    }
    Ok(val)
}

fn req_str_array(
    obj: &serde_json::Map<String, Value>,
    key: &str,
) -> Result<Vec<String>, &'static str> {
    let arr = obj
        .get(key)
        .and_then(Value::as_array)
        .ok_or("missing required string array")?;
    let mut out = Vec::with_capacity(arr.len());
    for item in arr {
        let s = item.as_str().ok_or("array element must be a string")?;
        if s.trim().is_empty() {
            return Err("array element must be non-empty");
        }
        out.push(s.to_owned());
    }
    Ok(out)
}

fn req_unique_str_array(
    obj: &serde_json::Map<String, Value>,
    key: &str,
) -> Result<Vec<String>, &'static str> {
    let items = req_str_array(obj, key)?;
    let mut seen = HashSet::with_capacity(items.len());
    for item in &items {
        if !seen.insert(item.as_str()) {
            return Err("duplicate tag in listing");
        }
    }
    Ok(items)
}

fn is_hex40(s: &str) -> bool {
    s.len() == 40
        && s.bytes()
            .all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
}

fn is_valid_id(id: &str) -> bool {
    let bytes = id.as_bytes();
    (2..=40).contains(&bytes.len())
        && (bytes[0].is_ascii_lowercase() || bytes[0].is_ascii_digit())
        && bytes
            .iter()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'-')
}

fn is_safe_command_name(name: &str) -> bool {
    !name.is_empty()
        && name != "."
        && name != ".."
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-'))
}

fn is_github_url(url: &str) -> bool {
    url == "https://github.com" || url.starts_with("https://github.com/")
}

fn known_program(id: &str) -> Option<Option<&'static str>> {
    match id {
        "antigravity-cli" => Some(Some("agy")),
        "boat-dev" => Some(Some("boat")),
        "claude-code" => Some(Some("claude")),
        "cline-cli" => Some(Some("cline")),
        "cloudroom" => Some(Some("room-cli")),
        "codespaces" => Some(Some("gh")),
        "copilot-cli" => Some(Some("copilot")),
        "cursor-cli" => Some(Some("agent")),
        "factory" => Some(Some("droid")),
        "fly-sprites" => Some(Some("sprite")),
        "gemini-cli" => Some(Some("gemini")),
        "junie-cli" => Some(Some("junie")),
        "kilo-code" => Some(Some("kilo")),
        "kimi-code" => Some(Some("kimi")),
        "kiro" => Some(Some("kiro-cli")),
        "mistral-vibe" => Some(Some("vibe")),
        "openclaw" => Some(Some("acpx")),
        "qwen-code" => Some(Some("qwen")),
        "warp-oz" => Some(Some("oz")),
        "local" | "cursor-cloud-agents" | "openhands-cloud" => Some(None),
        _ => None,
    }
}

fn req_str_or_str_array(
    obj: &serde_json::Map<String, Value>,
    key: &str,
) -> Result<Vec<String>, &'static str> {
    match obj.get(key) {
        Some(Value::String(s)) => {
            if s.trim().is_empty() {
                return Err("empty required string field");
            }
            Ok(vec![s.clone()])
        }
        Some(Value::Array(_)) => req_str_array(obj, key),
        _ => Err("missing required string or string array"),
    }
}

fn proof_has_github_url(proof: &serde_json::Map<String, Value>) -> bool {
    let check_entry = |entry: &Value| match entry {
        Value::String(s) => is_github_url(s),
        Value::Object(map) => ["url", "source"]
            .iter()
            .filter_map(|k| map.get(*k).and_then(Value::as_str))
            .any(is_github_url),
        _ => false,
    };
    ["receipt", "skill"]
        .iter()
        .filter_map(|k| proof.get(*k))
        .any(check_entry)
}
