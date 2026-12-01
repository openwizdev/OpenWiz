use std::collections::BTreeMap;
use std::fs;
use std::path::Path;
use std::process::{Command, Stdio};
use std::sync::Arc;

use openwiz_cli::update::{self, Context, FetchError, ReleaseSource};
use openwiz_core::messaging::sha256_hex;
use serde_json::{Value, json};

const TARGET: &str = "x86_64-unknown-linux-gnu";
const SOURCE_SHA: &str = "0123456789abcdef0123456789abcdef01234567";
const LATEST_URL: &str = "https://api.github.com/repos/openwizdev/OpenWiz/releases/latest";

const REQUIRED_ASSETS: &[(&str, &str)] = &[
    ("openwiz", "0700"),
    ("runtime/install.py", "0600"),
    ("runtime/pull.py", "0600"),
    ("runtime/skills/setup/SKILL.md", "0600"),
    ("runtime/skills/grill/SKILL.md", "0600"),
    ("runtime/skills/to-tickets/SKILL.md", "0600"),
    ("runtime/skills/launch-fleet/SKILL.md", "0600"),
    ("runtime/skills/launch-fleet/scripts/fleet.sh", "0700"),
    ("runtime/setup/setup.py", "0600"),
    ("runtime/setup/store.py", "0600"),
    ("runtime/setup/github_login.py", "0600"),
    ("runtime/github-app/setup.py", "0600"),
    ("runtime/github-app/app.py", "0600"),
    ("runtime/github-app/manifest.json", "0600"),
    ("runtime/cloudroom/cloudroom.py", "0600"),
    ("runtime/setup/init.py", "0600"),
];

struct FixtureSource {
    responses: BTreeMap<String, Result<Vec<u8>, FetchError>>,
}

impl ReleaseSource for FixtureSource {
    fn fetch(&self, url: &str, max_bytes: usize) -> Result<Vec<u8>, FetchError> {
        match self.responses.get(url) {
            Some(Ok(bytes)) if bytes.len() <= max_bytes => Ok(bytes.clone()),
            Some(Ok(_)) => Err(FetchError::Unavailable("exceeds byte bound".to_owned())),
            Some(Err(err)) => Err(err.clone()),
            None => Err(FetchError::NotFound),
        }
    }
}

fn build_tar_gz(entries: &[(&str, &str, &[u8])]) -> Vec<u8> {
    let payload: Vec<Value> = entries
        .iter()
        .map(|(path, mode, data)| {
            json!({
                "path": path,
                "mode": mode,
                "hex": data.iter().map(|b| format!("{b:02x}")).collect::<String>(),
            })
        })
        .collect();
    let script = concat!(
        "import io, json, sys, tarfile\n",
        "items = json.loads(sys.stdin.read())\n",
        "buf = io.BytesIO()\n",
        "with tarfile.open(fileobj=buf, mode='w:gz') as tar:\n",
        "    for item in items:\n",
        "        data = bytes.fromhex(item['hex'])\n",
        "        info = tarfile.TarInfo(item['path'])\n",
        "        info.size = len(data)\n",
        "        info.mode = int(item['mode'], 8)\n",
        "        tar.addfile(info, io.BytesIO(data))\n",
        "sys.stdout.buffer.write(buf.getvalue())\n",
    );
    let mut child = Command::new("/usr/bin/python3")
        .args(["-I", "-c", script])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    use std::io::Write;
    child
        .stdin
        .as_mut()
        .unwrap()
        .write_all(serde_json::to_string(&payload).unwrap().as_bytes())
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert!(
        out.status.success(),
        "tar builder failed: {}",
        String::from_utf8_lossy(&out.stderr)
    );
    out.stdout
}

struct FixtureRelease {
    responses: BTreeMap<String, Result<Vec<u8>, FetchError>>,
    manifest_url: String,
    sha256_url: String,
    sums_url: String,
    archive_url: String,
    manifest_name: String,
    archive_name: String,
}

fn valid_release(version: &str, body: &str) -> FixtureRelease {
    let identity = format!("openwiz.package.v1\n{version}\n{SOURCE_SHA}\n{TARGET}\n");
    let mut entries: Vec<(&str, &str, Vec<u8>)> = REQUIRED_ASSETS
        .iter()
        .map(|(path, mode)| (*path, *mode, format!("synthetic:{path}\n").into_bytes()))
        .collect();
    entries.push(("runtime/openwiz-build.txt", "0600", identity.into_bytes()));
    let tar_refs: Vec<(&str, &str, &[u8])> = entries
        .iter()
        .map(|(p, m, d)| (*p, *m, d.as_slice()))
        .collect();
    let archive = build_tar_gz(&tar_refs);
    let archive_sha = sha256_hex(&archive);
    let archive_name = format!("openwiz-{version}-{TARGET}.tar.gz");
    let manifest_name = format!("openwiz-{TARGET}.manifest.json");
    let assets: Vec<Value> = entries
        .iter()
        .map(|(path, mode, data)| {
            json!({
                "path": path,
                "sha256": sha256_hex(data),
                "bytes": data.len(),
                "mode": mode,
            })
        })
        .collect();
    let manifest = serde_json::to_vec(&json!({
        "schema": "openwiz.install.v1",
        "version": version,
        "source": SOURCE_SHA,
        "target": TARGET,
        "setup_api": 1,
        "archive": archive_name,
        "archive_sha256": archive_sha,
        "archive_bytes": archive.len(),
        "assets": assets,
    }))
    .unwrap();
    let manifest_sha = sha256_hex(&manifest);
    let prefix = format!("https://github.com/openwizdev/OpenWiz/releases/download/v{version}/");
    let sha256_url = format!("{prefix}openwiz-{TARGET}.sha256");
    let manifest_url = format!("{prefix}{manifest_name}");
    let sums_url = format!("{prefix}SHA256SUMS");
    let archive_url = format!("{prefix}{archive_name}");
    let release_record = serde_json::to_vec(&json!({
        "tag_name": format!("v{version}"),
        "draft": false,
        "prerelease": false,
        "body": body,
    }))
    .unwrap();
    let sha_line = format!("{manifest_sha}  {manifest_name}\n").into_bytes();
    // tools/release/package.py lists the versioned manifest name in SHA256SUMS,
    // never the stable `openwiz-<target>.manifest.json` alias.
    let sums = format!(
        "{manifest_sha}  openwiz-{version}-{TARGET}.manifest.json\n{archive_sha}  {archive_name}\n"
    )
    .into_bytes();

    let mut responses = BTreeMap::new();
    responses.insert(LATEST_URL.to_owned(), Ok(release_record));
    responses.insert(sha256_url.clone(), Ok(sha_line));
    responses.insert(manifest_url.clone(), Ok(manifest));
    responses.insert(sums_url.clone(), Ok(sums));
    responses.insert(archive_url.clone(), Ok(archive));
    FixtureRelease {
        responses,
        manifest_url,
        sha256_url,
        sums_url,
        archive_url,
        manifest_name,
        archive_name,
    }
}

fn run_check(
    current: &str,
    responses: BTreeMap<String, Result<Vec<u8>, FetchError>>,
    json_mode: bool,
) -> (i32, String, String) {
    let ctx = Context {
        current: current.to_owned(),
        target: TARGET.to_owned(),
        source: Arc::new(FixtureSource { responses }),
    };
    let mut args = vec!["--check".to_owned()];
    if json_mode {
        args.push("--json".to_owned());
    }
    let mut out = Vec::new();
    let mut err = Vec::new();
    let code = update::run(&args, &ctx, &mut out, &mut err);
    (
        code,
        String::from_utf8(out).unwrap(),
        String::from_utf8(err).unwrap(),
    )
}

fn assert_matches_update_schema(report: &Value) {
    let schema: Value = serde_json::from_str(
        &fs::read_to_string(Path::new(super::ROOT).join("contracts/update.v1.schema.json"))
            .unwrap(),
    )
    .unwrap();
    let obj = report.as_object().expect("report is JSON object");
    assert_eq!(obj.len(), 5, "exact five contract fields: {report}");
    for key in ["current", "latest", "verified", "reason", "changelog_line"] {
        assert!(obj.contains_key(key), "missing {key}");
    }
    let valid_ver = |v: &str| {
        let mut parts = v.split('.');
        let (Some("0"), Some(m), Some(p), None) =
            (parts.next(), parts.next(), parts.next(), parts.next())
        else {
            return false;
        };
        let comp = |s: &str| {
            !s.is_empty()
                && s.bytes().all(|b| b.is_ascii_digit())
                && (s == "0" || !s.starts_with('0'))
        };
        comp(m) && comp(p)
    };
    assert!(valid_ver(report["current"].as_str().unwrap()));
    if let Some(latest) = report["latest"].as_str() {
        assert!(valid_ver(latest));
    } else {
        assert!(report["latest"].is_null());
    }
    assert!(schema["properties"]["verified"]["type"] == "boolean");
    if report["verified"].as_bool().unwrap() {
        assert!(report["latest"].is_string());
        assert!(report["reason"].is_null() || report["reason"] == "not-newer");
        let line = report["changelog_line"].as_str().unwrap();
        assert!(!line.trim().is_empty() && !line.contains('\n') && !line.contains('\r'));
    } else {
        let reason = report["reason"].as_str().unwrap();
        assert!(
            matches!(
                reason,
                "release-record-missing"
                    | "release-record-invalid"
                    | "manifest-invalid"
                    | "checksum-invalid"
                    | "release-unavailable"
            ),
            "unexpected failure reason {reason}"
        );
        assert!(report["changelog_line"].is_null());
    }
}

#[test]
fn verified_newer_release_reports_verified_true_with_changelog_line_and_writes_nothing() {
    let fixture = valid_release(
        "0.1.10",
        "## Highlights\n\n- OpenWiz 0.1.10 reports verified updates. More detail follows.\n",
    );
    let (code, stdout, stderr) = run_check("0.1.9", fixture.responses.clone(), true);
    assert_eq!(code, 0, "stderr: {stderr}");
    assert!(stderr.is_empty());
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(
        report,
        json!({
            "current": "0.1.9",
            "latest": "0.1.10",
            "verified": true,
            "reason": null,
            "changelog_line": "OpenWiz 0.1.10 reports verified updates."
        })
    );

    let (tcode, text, terr) = run_check("0.1.9", fixture.responses, false);
    assert_eq!(tcode, 0, "stderr: {terr}");
    assert!(terr.is_empty());
    assert!(text.contains("0.1.10"), "{text}");
    assert!(
        text.contains("OpenWiz 0.1.10 reports verified updates."),
        "{text}"
    );
    assert!(text.contains("openwiz update --yes"), "{text}");
}

#[test]
fn bad_checksum_reports_checksum_invalid_and_never_offers() {
    let mut bad_sha = valid_release("0.1.10", "OpenWiz 0.1.10 adds verified updates.");
    bad_sha.responses.insert(
        bad_sha.sha256_url.clone(),
        Ok(format!("{}  {}\n", "0".repeat(64), bad_sha.manifest_name).into_bytes()),
    );
    let (code, stdout, _) = run_check("0.1.9", bad_sha.responses.clone(), true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(report["verified"], false);
    assert_eq!(report["reason"], "checksum-invalid");
    assert!(report["changelog_line"].is_null());

    let (_, text, _) = run_check("0.1.9", bad_sha.responses, false);
    assert!(
        !text.contains("--yes"),
        "unverified release offered: {text}"
    );

    let mut bad_sums = valid_release("0.1.10", "OpenWiz 0.1.10 adds verified updates.");
    bad_sums.responses.insert(
        bad_sums.sums_url.clone(),
        Ok(format!("{}  {}\n", "f".repeat(64), bad_sums.archive_name).into_bytes()),
    );
    let (code, stdout, _) = run_check("0.1.9", bad_sums.responses, true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(report["verified"], false);
    assert_eq!(report["reason"], "checksum-invalid");

    let mut bad_archive = valid_release("0.1.10", "OpenWiz 0.1.10 adds verified updates.");
    if let Some(Ok(bytes)) = bad_archive.responses.get_mut(&bad_archive.archive_url) {
        bytes[0] ^= 0xff;
    }
    let (code, stdout, _) = run_check("0.1.9", bad_archive.responses, true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(report["verified"], false);
    assert_eq!(report["reason"], "checksum-invalid");
}

#[test]
fn bad_manifest_reports_manifest_invalid_and_never_offers() {
    let mut wrong_target = valid_release("0.1.10", "OpenWiz 0.1.10 adds verified updates.");
    let bad_manifest = serde_json::to_vec(&json!({
        "schema": "openwiz.install.v1",
        "version": "0.1.10",
        "source": SOURCE_SHA,
        "target": "aarch64-apple-darwin",
        "setup_api": 1,
        "archive": wrong_target.archive_name,
        "archive_sha256": "a".repeat(64),
        "archive_bytes": 10,
        "assets": [],
    }))
    .unwrap();
    let bad_sha = sha256_hex(&bad_manifest);
    wrong_target.responses.insert(
        wrong_target.sha256_url.clone(),
        Ok(format!("{bad_sha}  {}\n", wrong_target.manifest_name).into_bytes()),
    );
    wrong_target
        .responses
        .insert(wrong_target.manifest_url.clone(), Ok(bad_manifest));
    let (code, stdout, _) = run_check("0.1.9", wrong_target.responses.clone(), true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(report["verified"], false);
    assert_eq!(report["reason"], "manifest-invalid");
    assert!(report["changelog_line"].is_null());

    let (_, text, _) = run_check("0.1.9", wrong_target.responses, false);
    assert!(!text.contains("--yes"), "bad manifest offered: {text}");

    // tools/install/install refuses an archive name outside
    // openwiz-<version>-<arch>-<os>.tar.gz before it downloads anything.
    for name in [
        "evil.tar.gz",
        "openwiz-latest-x86_64-unknown-linux-gnu.tar.gz",
    ] {
        let mut odd_name = valid_release("0.1.10", "OpenWiz 0.1.10 adds verified updates.");
        let Some(Ok(raw)) = odd_name.responses.get(&odd_name.manifest_url) else {
            panic!("fixture manifest");
        };
        let mut manifest: Value = serde_json::from_slice(raw).unwrap();
        manifest["archive"] = json!(name);
        let raw = serde_json::to_vec(&manifest).unwrap();
        let sha = sha256_hex(&raw);
        odd_name.responses.insert(
            odd_name.sha256_url.clone(),
            Ok(format!("{sha}  {}\n", odd_name.manifest_name).into_bytes()),
        );
        odd_name
            .responses
            .insert(odd_name.manifest_url.clone(), Ok(raw));
        let (code, stdout, _) = run_check("0.1.9", odd_name.responses, true);
        assert_eq!(code, 0);
        let report: Value = serde_json::from_str(stdout.trim()).unwrap();
        assert_eq!(report["verified"], false, "{name}");
        assert_eq!(report["reason"], "manifest-invalid", "{name}");
    }
}

#[test]
fn missing_release_record_reports_release_record_missing_and_never_offers() {
    let mut missing = valid_release("0.1.10", "OpenWiz 0.1.10 adds verified updates.");
    missing
        .responses
        .insert(LATEST_URL.to_owned(), Err(FetchError::NotFound));
    let (code, stdout, _) = run_check("0.1.9", missing.responses.clone(), true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(
        report,
        json!({
            "current": "0.1.9",
            "latest": null,
            "verified": false,
            "reason": "release-record-missing",
            "changelog_line": null
        })
    );

    let (_, text, _) = run_check("0.1.9", missing.responses, false);
    assert!(!text.contains("--yes"), "missing record offered: {text}");
}

#[test]
fn older_and_equal_verified_releases_report_not_newer_and_never_offer() {
    let older = valid_release("0.1.9", "OpenWiz 0.1.9 keeps drivers.");
    let (code, stdout, _) = run_check("0.1.10", older.responses.clone(), true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(
        report,
        json!({
            "current": "0.1.10",
            "latest": "0.1.9",
            "verified": true,
            "reason": "not-newer",
            "changelog_line": "OpenWiz 0.1.9 keeps drivers."
        })
    );
    let (_, text, _) = run_check("0.1.10", older.responses, false);
    assert!(!text.contains("--yes"), "older release offered: {text}");

    let equal = valid_release("0.1.10", "OpenWiz 0.1.10 keeps drivers.");
    let (code, stdout, _) = run_check("0.1.10", equal.responses, true);
    assert_eq!(code, 0);
    let report: Value = serde_json::from_str(stdout.trim()).unwrap();
    assert_matches_update_schema(&report);
    assert_eq!(report["verified"], true);
    assert_eq!(report["reason"], "not-newer");
}

#[test]
fn update_usage_errors_and_help_agent_do_not_write_state() {
    let sandbox = super::Sandbox::new();
    for args in [
        vec!["update"],
        vec!["update", "--unknown"],
        vec!["update", "--check", "--check"],
        vec!["update", "--check=true"],
        vec!["update", "--check", "extra"],
    ] {
        let out = sandbox.run(&args);
        assert_eq!(out.status.code(), Some(2), "{args:?}");
    }
    let help = sandbox.run(&["update", "--help"]);
    assert_eq!(help.status.code(), Some(0));
    assert!(String::from_utf8_lossy(&help.stdout).contains("openwiz update --check"));
    assert!(!sandbox.0.join("state").exists());
    assert!(!sandbox.0.join("home").exists());
    assert!(!sandbox.0.join("calls").exists());

    let catalogue = super::discovered();
    let commands = catalogue["commands"].as_array().unwrap();
    let entry = commands
        .iter()
        .find(|c| c["name"] == "update.check")
        .expect("help --agent lists update.check");
    assert_eq!(entry["required_flags"], json!(["--check"]));
    assert_eq!(entry["effects"], json!(["source_read"]));
}
