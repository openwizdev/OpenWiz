use serde::Serialize;
use serde_json::Value;

#[derive(Clone, Debug, Eq, Ord, PartialEq, PartialOrd, Serialize)]
pub struct Version(String);

impl Version {
    pub fn parse(text: &str) -> Option<Self> {
        Some(Self(text.into()))
    }
}

impl std::fmt::Display for Version {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.write_str(&self.0)
    }
}

#[derive(Debug, Serialize)]
pub struct CheckReport(Value);

impl CheckReport {
    pub fn verified(_: Version, _: Version, line: &str) -> Option<Self> {
        Some(Self(Value::from(line)))
    }
    pub fn is_offer(&self) -> bool {
        false
    }
}

pub fn first_changelog_line(notes: &str) -> Option<&str> {
    notes.lines().next()
}

pub fn parse_report(bytes: &[u8]) -> Option<CheckReport> {
    serde_json::from_slice(bytes).ok().map(CheckReport)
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
        for bad in [b"".as_slice(), b"\xff", b"[]", &bytes[..bytes.len()/2],
            br#"{"current":"0.1.9","latest":"0.1.10","verified":false,"verified":true,"reason":null,"changelog_line":"Fixed."}"#] {
            assert!(parse_report(bad).is_none());
        }
        assert_eq!(serde_json::to_vec(&saved).unwrap(), before);
        assert!(parse_report(bytes).unwrap().is_offer());
    }
}
