mod bundle;

use super::{IndexSource, ListingStatus, MarketListing, is_hex40, read_index};
use bundle::{Build, Skill, checked_file, new_file, private_dir};
use openwiz_core::json_once;
use serde_json::{Value, json};
use std::fs::{self, File};
use std::io::{self, Write};
use std::path::Path;
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};

const REFUSAL: &str = "listed only: no verified package yet";
const KIT: [&str; 7] = [
    "kernel/driver-kit/kit.py",
    "kernel/driver-kit/schema.json",
    "kernel/records-kit/check.py",
    "kernel/driver-kit/hostkey.py",
    "kernel/driver-kit/hosts.json",
    "wizskills.lock",
    "openwiz-build.txt",
];

enum Pinned<'a> {
    Skill { name: &'a str, source: &'a str },
    Driver { name: &'a str, package: &'a Value },
}

enum Package<'a> {
    Skill(Skill),
    Driver { name: &'a str, package: &'a Value },
}

fn name_ok(s: &str) -> bool {
    s.len() <= 40
        && s.split('-').all(|word| {
            !word.is_empty()
                && word
                    .bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        })
}

fn valid_version(text: &str) -> bool {
    text.split('.').count() == 3
        && text
            .split('.')
            .all(|v| v.parse::<u64>().is_ok_and(|n| n.to_string() == v))
}

fn receipt_matches(receipt: &str, id: &str, commit: &str) -> bool {
    let Some(date) = receipt
        .strip_prefix(&format!("receipts/{id}/"))
        .and_then(|s| s.strip_suffix(&format!("-{}.txt", commit.get(..12).unwrap_or_default())))
    else {
        return false;
    };
    date.len() == 10
        && date.bytes().enumerate().all(|(i, b)| {
            if matches!(i, 4 | 7) {
                b == b'-'
            } else {
                b.is_ascii_digit()
            }
        })
}

fn package<'a>(item: &'a MarketListing, all: &[MarketListing]) -> Option<Pinned<'a>> {
    let tagged = |tag| {
        item.category
            .as_deref()
            .map_or_else(|| item.tags.iter().any(|t| t == tag), |kind| kind == tag)
    };
    if item.status != ListingStatus::Verified
        || item.stage != "available"
        || tagged("skill") == tagged("driver")
    {
        return None;
    }
    if tagged("skill") && !item.has_package {
        let name = item.id.strip_prefix("wizskills-")?;
        let source = item.details["proof"]["skill"]["source"].as_str()?;
        let pin = source.strip_prefix("openwizdev/WizSkills@")?;
        return (name_ok(name) && is_hex40(pin)).then_some(Pinned::Skill { name, source });
    }
    let name = item.package_driver.as_deref()?;
    let p = &item.details["package"];
    let repo = p["repository"].as_str()?;
    let version = p["version"].as_str()?;
    let digest = p["sha256"].as_str()?;
    let receipt = item.details["proof"]["receipt"]["path"].as_str()?;
    if !tagged("driver")
        || !name_ok(name)
        || all
            .iter()
            .filter(|x| x.package_driver.as_deref() == Some(name))
            .count()
            != 1
        || p.as_object()?.len() != 7
        || !is_hex40(p["commit"].as_str()?)
        || !is_hex40(p["kit_commit"].as_str()?)
        || digest.len() != 64
        || !digest
            .bytes()
            .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
        || !valid_version(version)
        || !receipt_matches(receipt, &item.id, p["commit"].as_str()?)
        || (item.key_host.is_some()
            && !item.details["key_host"].as_object().is_some_and(|host| {
                host.len() == 3
                    && ["origin", "variable", "keychain"]
                        .iter()
                        .all(|key| host.get(*key).is_some_and(Value::is_string))
            }))
        || repo.split('/').count() != 2
        || !repo.split('/').all(|x| {
            !x.is_empty()
                && !x.starts_with('.')
                && x.bytes()
                    .all(|b| b.is_ascii_alphanumeric() || b"._-".contains(&b))
        })
        || p["asset_url"]
            != format!("https://github.com/{repo}/releases/download/v{version}/driver.tar.gz")
    {
        return None;
    }
    Some(Pinned::Driver { name, package: p })
}

fn field(item: &MarketListing, key: &str) -> String {
    item.details
        .get(key)
        .or_else(|| item.details["permissions"].get(key))
        .filter(|v| !v.is_null())
        .map_or_else(|| "not declared".into(), Value::to_string)
}

pub(super) fn run(
    source: &dyn IndexSource,
    id: &str,
    yes: bool,
    out: &mut dyn Write,
) -> Result<(), String> {
    let index = read_index(source).map_err(|e| e.reason().to_owned())?;
    let item = index
        .listings
        .iter()
        .find(|l| l.id == id)
        .ok_or("listing not found")?;
    let status = if item.status == ListingStatus::Verified {
        "verified"
    } else {
        "listed"
    };
    let mut card = format!(
        "{} [{status}] {}\n{}\nPublisher: {}\nRepositories: {}\nSecrets: {}\nNetwork: {}\nMoney: {}\nCost: {}\n",
        id,
        field(item, "name"),
        field(item, "summary"),
        field(item, "publisher"),
        field(item, "repositories"),
        field(item, "secrets"),
        field(item, "network"),
        field(item, "money"),
        field(item, "cost")
    );
    let Some(pinned) = package(item, &index.listings) else {
        if yes {
            return Err(REFUSAL.into());
        }
        return writeln!(out, "{card}Files: none\n{REFUSAL}")
            .and_then(|()| out.flush())
            .map_err(|e| e.to_string());
    };
    let build = Build::selected().map_err(|e| e.to_string())?;
    let plan = match pinned {
        Pinned::Skill { name, source } => {
            Package::Skill(build.skill(name, source).map_err(|e| e.to_string())?)
        }
        Pinned::Driver { name, package } => {
            build
                .driver_matches(package, &item.publisher)
                .map_err(|e| e.to_string())?;
            Package::Driver { name, package }
        }
    };
    let log = build.state.join("market/installs.jsonl");
    let mut paths = Vec::new();
    let (version, pin) = match &plan {
        Package::Skill(skill) => {
            for dest in &skill.targets {
                paths.extend(skill.files.keys().map(|file| dest.join(file)));
            }
            card.push_str("Bundled skill. Runs with the agent's access when used.\n");
            (skill.version.as_str(), skill.pin.as_str())
        }
        Package::Driver { name, package } => {
            let dir = build.root.join("drivers").join(name);
            paths.extend(
                [
                    "driver",
                    "schema.json",
                    "README.md",
                    "approval.json",
                    "approval-source",
                ]
                .map(|f| dir.join(f)),
            );
            if item.key_host.is_some() {
                paths.push(dir.join("key-host.json"));
            }
            for file in KIT {
                let path = build.root.join(file);
                if !path.try_exists().map_err(|e| e.to_string())? {
                    paths.push(path);
                }
            }
            card.push_str(&format!(
                "Driver from {}. Fetches from GitHub and runs driver checks. Terminal consent may be required.\nKey host: {}\n",
                package["repository"],field(item,"key_host")
            ));
            (
                package["version"].as_str().unwrap(),
                package["commit"].as_str().unwrap(),
            )
        }
    };
    card.push_str(&format!(
        "Version: {version} @ {pin}\nFiles to install or update:\n"
    ));
    paths.push(log.clone());
    for path in paths {
        card.push_str(&format!("  {path:?}\n"));
    }
    if !yes {
        return out
            .write_all(card.as_bytes())
            .and_then(|()| out.flush())
            .map_err(|e| e.to_string());
    }
    build.verify_owner().map_err(|e| e.to_string())?;
    let time = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_err(|e| e.to_string())?
        .as_secs();
    let receipt = json!({"id":id,"version":version,"ref":pin,"time":time});
    record(&log, receipt, || match &plan {
        Package::Skill(skill) => skill.copy(),
        Package::Driver { name, package } => {
            fetch_driver(yes, &build, name, &index.commit, package, &item.publisher)
        }
    })
    .map_err(|e| e.to_string())?;
    writeln!(out, "Installed {id}.")
        .and_then(|()| out.flush())
        .map_err(|e| e.to_string())
}

fn valid_row(line: &[u8]) -> bool {
    let Ok(row) = json_once::parse(line, false) else {
        return false;
    };
    row.as_object().is_some_and(|obj| obj.len() == 4)
        && row["id"].as_str().is_some_and(super::is_valid_id)
        && row["version"].as_str().is_some_and(valid_version)
        && row["ref"].as_str().is_some_and(is_hex40)
        && row["time"].is_u64()
}

fn record(log: &Path, receipt: Value, install: impl FnOnce() -> io::Result<()>) -> io::Result<()> {
    let dir = log.parent().unwrap();
    private_dir(dir)?;
    let lock = File::open(dir)?;
    lock.try_lock()
        .map_err(|_| io::Error::other("another market install is running"))?;
    let old = match checked_file(log) {
        Ok(bytes) => bytes,
        Err(e) if e.kind() == io::ErrorKind::NotFound => Vec::new(),
        Err(e) => return Err(e),
    };
    if !old.is_empty()
        && (!old.ends_with(b"\n")
            || old
                .split_inclusive(|b| *b == b'\n')
                .any(|line| !valid_row(line)))
    {
        return Err(io::Error::other(
            "incomplete market history; repair installs.jsonl first",
        ));
    }
    let temp = dir.join(format!(".installs-{}", std::process::id()));
    let mut file = new_file(&temp, 0o600)?;
    let result = (|| {
        file.write_all(&old)?;
        writeln!(file, "{receipt}")?;
        file.sync_all()?;
        install()?;
        fs::rename(&temp, log)
    })();
    if result.is_err() {
        let _ = fs::remove_file(temp);
    }
    result
}

fn fetch_driver(
    yes: bool,
    build: &Build,
    name: &str,
    commit: &str,
    package: &Value,
    publisher: &str,
) -> io::Result<()> {
    if !yes || !name_ok(name) || !is_hex40(commit) {
        return Err(io::Error::other(REFUSAL));
    }
    let script = "runtime/drivers/fetch.py";
    build.asset(script)?;
    let mut child = std::process::Command::new("/usr/bin/python3")
        .arg("-I")
        .arg(build.path.join(script))
        .args(["add", name, "--root"])
        .arg(&build.root)
        .arg("--build")
        .arg(&build.path)
        .args(["--market-commit", commit])
        .env_clear()
        .stdin(std::process::Stdio::inherit())
        .stdout(std::process::Stdio::piped())
        .stderr(std::process::Stdio::inherit())
        .spawn()?;
    let limit = Instant::now() + Duration::from_secs(300);
    loop {
        match child.try_wait() {
            Ok(Some(_)) => break,
            Ok(None) if Instant::now() < limit => std::thread::sleep(Duration::from_millis(25)),
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(io::Error::other(
                    "driver fetch timed out or could not be observed",
                ));
            }
        }
    }
    rustix::fs::fcntl_setfl(child.stdout.as_ref().unwrap(), rustix::fs::OFlags::NONBLOCK)?;
    let output = child.wait_with_output()?;
    let reply = json_once::parse(&output.stdout, false).ok();
    if !output.status.success()
        || reply
            != Some(
                json!({"name":name,"version":package["version"],"publisher":publisher,"repository":package["repository"],"sha256":package["sha256"]}),
            )
    {
        return Err(io::Error::other(
            "driver install not confirmed; check the selected build and run in a terminal",
        ));
    }
    Ok(())
}
