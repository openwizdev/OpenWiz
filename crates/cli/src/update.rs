use std::io::Write;
use std::sync::Arc;

use serde::Serialize;

use crate::{EXIT_OK, EXIT_USAGE, UsageError};

pub const USAGE: &str = "  openwiz update --check [--json]\n";
pub const HELP: &str = "update --check [--json]
  Checks the latest published OpenWiz release without signing in, verifies its
  checksums, manifest, archive members and release record, and prints one
  report without changing anything on this machine.
";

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
    fn fetch(&self, _url: &str, _max_bytes: usize) -> Result<Vec<u8>, FetchError> {
        Err(FetchError::Unavailable("not implemented".to_owned()))
    }
}

pub struct Context {
    pub current: String,
    pub target: String,
    pub source: Arc<dyn ReleaseSource>,
}

impl Context {
    pub fn system() -> Self {
        Self {
            current: "0.0.1".to_owned(),
            target: "x86_64-unknown-linux-gnu".to_owned(),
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

pub fn parse(args: &[String]) -> Result<Parsed, UsageError> {
    if args.is_empty() {
        return Err(UsageError("update requires --check".to_owned()));
    }
    Ok(Parsed::Check {
        json: args.iter().any(|a| a == "--json"),
    })
}

pub fn check(ctx: &Context) -> Report {
    Report {
        current: ctx.current.clone(),
        latest: None,
        verified: false,
        reason: Some("release-unavailable".to_owned()),
        changelog_line: None,
    }
}

pub fn run(args: &[String], ctx: &Context, out: &mut dyn Write, err: &mut dyn Write) -> i32 {
    let parsed = match parse(args) {
        Ok(parsed) => parsed,
        Err(UsageError(msg)) => {
            let _ = writeln!(err, "openwiz: {msg}");
            return EXIT_USAGE;
        }
    };
    let report = check(ctx);
    let _ = match parsed {
        Parsed::Help { .. } => writeln!(out, "{USAGE}"),
        Parsed::Check { json: true } => {
            writeln!(out, "{}", serde_json::to_string(&report).unwrap())
        }
        Parsed::Check { json: false } => writeln!(out, "stub"),
    };
    EXIT_OK
}
