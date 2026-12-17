use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::{cmp::Ordering, fmt};

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
pub struct Version(String);

impl Version {
    pub fn parse(text: &str) -> Option<Self> {
        let (minor, patch) = text.strip_prefix("0.")?.split_once('.')?;
        let valid = |s: &str| {
            !s.is_empty()
                && (s == "0" || !s.starts_with('0'))
                && s.bytes().all(|b| b.is_ascii_digit())
        };
        (valid(minor) && valid(patch)).then(|| Self(text.into()))
    }

    fn components(&self) -> impl Iterator<Item = (usize, &str)> {
        self.0.split('.').map(|digits| (digits.len(), digits))
    }
}

impl Ord for Version {
    fn cmp(&self, other: &Self) -> Ordering {
        self.components().cmp(other.components())
    }
}

impl PartialOrd for Version {
    fn partial_cmp(&self, other: &Self) -> Option<Ordering> {
        Some(self.cmp(other))
    }
}

impl fmt::Display for Version {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum FailureReason {
    ReleaseRecordMissing,
    ReleaseRecordInvalid,
    ManifestInvalid,
    ChecksumInvalid,
    ReleaseUnavailable,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq, Serialize)]
pub enum Reason {
    #[serde(rename = "not-newer")]
    NotNewer,
    #[serde(untagged)]
    Failure(FailureReason),
}

#[derive(Clone, Debug, Eq, PartialEq, Serialize)]
pub struct CheckReport {
    current: Version,
    latest: Option<Version>,
    verified: bool,
    reason: Option<Reason>,
    changelog_line: Option<String>,
}

impl CheckReport {
    pub fn verified(current: Version, latest: Version, changelog_line: &str) -> Option<Self> {
        if !valid_line(changelog_line) {
            return None;
        }
        let reason = (latest <= current).then_some(Reason::NotNewer);
        Some(Self {
            current,
            latest: Some(latest),
            verified: true,
            reason,
            changelog_line: Some(changelog_line.into()),
        })
    }

    pub fn unverified(current: Version, latest: Option<Version>, reason: FailureReason) -> Self {
        Self {
            current,
            latest,
            verified: false,
            reason: Some(Reason::Failure(reason)),
            changelog_line: None,
        }
    }

    pub fn is_offer(&self) -> bool {
        self.verified && self.reason.is_none()
    }

    pub fn current(&self) -> &Version {
        &self.current
    }
    pub fn latest(&self) -> Option<&Version> {
        self.latest.as_ref()
    }
    pub fn is_verified(&self) -> bool {
        self.verified
    }
    pub fn reason(&self) -> Option<Reason> {
        self.reason
    }
    pub fn changelog_line(&self) -> Option<&str> {
        self.changelog_line.as_deref()
    }
}

fn valid_line(line: &str) -> bool {
    !line.trim().is_empty() && !line.contains(['\r', '\n', '\u{85}', '\u{2028}', '\u{2029}'])
}

pub fn first_changelog_line(notes: &str) -> Option<&str> {
    for raw in notes.lines() {
        if raw.contains(['\r', '\u{85}', '\u{2028}', '\u{2029}']) {
            return None;
        }
        let line = raw.trim_start();
        if line.starts_with('#') {
            continue;
        }
        let text = ["- ", "* ", "+ "]
            .iter()
            .find_map(|prefix| line.strip_prefix(prefix))
            .unwrap_or(line)
            .trim();
        if !text.is_empty() {
            for (index, _) in text.match_indices(['.', '!', '?']) {
                if text[index + 1..].starts_with(char::is_whitespace) {
                    return Some(&text[..=index]);
                }
            }
            return Some(text);
        }
    }
    None
}

pub fn parse_report(bytes: &[u8]) -> Option<CheckReport> {
    let value = crate::json_once::parse(bytes, false).ok()?;
    let fields = value.as_object()?;
    if fields.len() != 5 {
        return None;
    }
    let current = Version::parse(fields.get("current")?.as_str()?)?;
    let latest = match fields.get("latest")? {
        Value::Null => None,
        version => Some(Version::parse(version.as_str()?)?),
    };
    let reason = fields.get("reason")?;
    let line = fields.get("changelog_line")?;
    if fields.get("verified")?.as_bool()? {
        let report = CheckReport::verified(current, latest?, line.as_str()?)?;
        let matches = if report.is_offer() {
            reason.is_null()
        } else {
            reason == "not-newer"
        };
        matches.then_some(report)
    } else {
        if !line.is_null() || !reason.is_string() {
            return None;
        }
        let failure = serde_json::from_value(reason.clone()).ok()?;
        Some(CheckReport::unverified(current, latest, failure))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    macro_rules! fixture {
        ($name:literal) => {
            include_bytes!(concat!(
                "../../../contracts/fixtures/update/",
                $name,
                ".json"
            ))
            .as_slice()
        };
    }

    #[test]
    fn fixture_offers_and_round_trips() {
        for (bytes, offer) in [
            (fixture!("verified"), true),
            (fixture!("older-release"), false),
            (fixture!("bad-checksum"), false),
            (fixture!("bad-manifest"), false),
            (fixture!("missing-release-record"), false),
        ] {
            let report = parse_report(bytes).unwrap();
            assert_eq!(report.is_offer(), offer);
            let wire = serde_json::to_vec(&report).unwrap();
            assert_eq!(
                serde_json::from_slice::<Value>(&wire).unwrap(),
                serde_json::from_slice::<Value>(bytes).unwrap()
            );
            assert_eq!(parse_report(&wire).unwrap().is_offer(), offer);
        }
    }

    #[test]
    fn canonical_numeric_versions() {
        let version = |s: &str| Version::parse(s).unwrap();
        assert!(version("0.1.10") > version("0.1.9"));
        assert!(version("0.10.0") > version("0.9.999"));
        assert!(version("0.0.18446744073709551616") > version("0.0.99"));
        assert_eq!(version("0.0.0").to_string(), "0.0.0");
        for bad in [
            "", "0.1", "0..1", "0.1.", "0.01.9", "0.1.00", "v0.1.9", "1.0.0", "0.1.+1", "0.1.９",
            "0.1.1.0", "0.1.1\n",
        ] {
            assert!(Version::parse(bad).is_none(), "{bad:?}");
        }
    }

    #[test]
    fn changelog_and_equal_release() {
        let v = Version::parse("0.1.9").unwrap();
        for marker in ["- ", "* ", "+ ", ""] {
            let notes = format!("\r\n  ## Changes\r\n  {marker}Fixed setup.  \r\nMore.");
            assert_eq!(first_changelog_line(&notes), Some("Fixed setup."));
        }
        assert_eq!(first_changelog_line("# Title\n  \n- "), None);
        for bad in ["", " \t", "a\rb", "a\u{85}b", "a\u{2028}b", "a\u{2029}b"] {
            assert_eq!(first_changelog_line(bad), None);
            assert!(CheckReport::verified(v.clone(), v.clone(), bad).is_none());
        }
        assert!(CheckReport::verified(v.clone(), v.clone(), "a\nb").is_none());
        let equal = CheckReport::verified(v.clone(), v, "Fixed setup.").unwrap();
        assert!(!equal.is_offer());
        assert_eq!(json!(equal)["reason"], "not-newer");
    }

    #[test]
    fn first_sentence_keeps_version_dots() {
        let notes = "## Changes\n- Fixed setup in 0.1.10. More details.";
        assert_eq!(first_changelog_line(notes), Some("Fixed setup in 0.1.10."));
    }

    #[test]
    fn strict_report_shape_and_reasons() {
        let good: Value = serde_json::from_slice(fixture!("verified")).unwrap();
        let failed: Value = serde_json::from_slice(fixture!("bad-checksum")).unwrap();
        let accepts = |v: &Value| parse_report(&serde_json::to_vec(v).unwrap()).is_some();
        for key in failed.as_object().unwrap().keys() {
            let mut missing = failed.clone();
            missing.as_object_mut().unwrap().remove(key);
            assert!(!accepts(&missing), "{key}");
        }
        for (key, value) in [
            ("extra", json!(null)),
            ("current", json!("0.01.9")),
            ("latest", json!("v0.1.9")),
            ("latest", json!("1.0.0")),
            ("latest", Value::Null),
            ("latest", json!("0.1.9")),
            ("verified", json!("true")),
            ("reason", json!("not-newer")),
            ("reason", json!("checksum-invalid")),
            ("changelog_line", json!(" ")),
            ("changelog_line", json!("a\nb")),
            ("changelog_line", Value::Null),
        ] {
            let mut bad = good.clone();
            bad[key] = value;
            assert!(!accepts(&bad), "{key}");
        }
        let mut bad = failed.clone();
        bad["changelog_line"] = json!("Unsafe.");
        assert!(!accepts(&bad));
        for reason in [
            json!(null),
            json!("not-newer"),
            json!("other"),
            json!({"checksum-invalid":null}),
        ] {
            let mut bad = failed.clone();
            bad["reason"] = reason;
            assert!(!accepts(&bad));
        }
        for reason in ["release-record-invalid", "release-unavailable"] {
            let mut valid = failed.clone();
            valid["reason"] = json!(reason);
            assert!(accepts(&valid));
        }
    }

    #[test]
    fn incomplete_or_ambiguous_read_then_retry() {
        let bytes = fixture!("verified");
        let saved = parse_report(bytes).unwrap();
        let before = serde_json::to_vec(&saved).unwrap();
        let duplicate = br#"{"current":"0.1.9","latest":"0.1.10","verified":false,"verified":true,"reason":null,"changelog_line":"Fixed."}"#;
        for bad in [
            b"".as_slice(),
            b"\xff",
            b"[]",
            &bytes[..bytes.len() / 2],
            duplicate,
        ] {
            assert!(parse_report(bad).is_none());
        }
        assert_eq!(serde_json::to_vec(&saved).unwrap(), before);
        assert!(parse_report(bytes).unwrap().is_offer());
    }
}
