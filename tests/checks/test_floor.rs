use std::env;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Command;

const TESTS: &str = env!("CARGO_MANIFEST_DIR");

fn root() -> PathBuf {
    Path::new(TESTS).parent().unwrap().to_path_buf()
}

fn check(case: &str, floor: &str, log: &str) -> (bool, String) {
    let dir = env::temp_dir().join(format!("openwiz-test-floor-{case}-{}", std::process::id()));
    fs::create_dir_all(&dir).unwrap();
    let (floor_file, log_file) = (dir.join("floor.json"), dir.join("run.log"));
    fs::write(&floor_file, floor).unwrap();
    fs::write(&log_file, log).unwrap();
    let out = Command::new("sh")
        .current_dir(root())
        .arg("ci/rust-tests.sh")
        .arg("--floor-check")
        .arg(&floor_file)
        .arg(&log_file)
        .output()
        .expect("run sh");
    let _ = fs::remove_dir_all(&dir);
    let text =
        String::from_utf8_lossy(&out.stdout).into_owned() + &String::from_utf8_lossy(&out.stderr);
    (out.status.success(), text)
}

fn summary(n: u32) -> String {
    format!(
        "running 3 tests\n\
         test result: ok. {a} passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s\n\
         \x20  Doc-tests openwiz_core\n\
         test result: ok. 0 passed; 0 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.00s\n\
         test result: FAILED. 500 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out; finished in 0.01s\n\
         a test printed: test result: ok. 900 passed\n\
         test result: ok. {b} passed; 0 failed; 2 ignored; 0 measured; 4 filtered out; finished in 0.02s\n",
        a = n / 2,
        b = n - n / 2,
    )
}

const FLOOR: &str = "{\"rust\": 100}\n";
const HINT: &str =
    "rust-tests: ran 201 tests, more than 100 over the floor 100: raise it in ci/test-floor.json";

#[test]
fn a_run_below_the_floor_fails_with_one_line() {
    let (ok, out) = check("below", FLOOR, &summary(99));
    assert!(!ok, "a run below the floor passed:\n{out}");
    assert!(
        out.lines()
            .any(|l| l == "ran 99 tests, floor is 100: a suite stopped loading"),
        "no floor line:\n{out}"
    );
}

#[test]
fn a_run_at_the_floor_passes_and_prints_the_count() {
    let (ok, out) = check("at", FLOOR, &summary(100));
    assert!(ok, "a run at the floor failed:\n{out}");
    assert!(
        out.lines()
            .any(|l| l == "rust-tests: ran 100 tests, floor is 100"),
        "no count:\n{out}"
    );
    assert!(!out.contains("raise it"), "a hint at the floor:\n{out}");
}

#[test]
fn a_run_far_above_the_floor_passes_with_a_hint() {
    let (ok, out) = check("above", FLOOR, &summary(201));
    assert!(ok, "a run above the floor failed:\n{out}");
    assert!(out.lines().any(|l| l == HINT), "no hint:\n{out}");
    let (ok, out) = check("edge", FLOOR, &summary(200));
    assert!(
        ok && !out.contains("raise it"),
        "a hint at the floor plus 100:\n{out}"
    );
}

#[test]
fn an_unreadable_floor_fails_closed() {
    for floor in [
        "{}",
        "{\"rust\": -5}",
        "{\"rust\": \"100\"}",
        "{\"rust\": 100, \"x\": 1}",
    ] {
        let (ok, out) = check("bad", floor, &summary(1000));
        assert!(!ok, "floor {floor} passed:\n{out}");
        assert!(out.contains("has no rust floor"), "floor {floor}:\n{out}");
    }
}

#[test]
fn the_committed_floor_is_a_positive_multiple_of_ten() {
    let text = fs::read_to_string(root().join("ci/test-floor.json")).expect("ci/test-floor.json");
    let value: serde_json::Value = serde_json::from_str(&text).unwrap();
    let object = value.as_object().unwrap();
    assert_eq!(object.len(), 1, "only the rust floor: {text}");
    let floor = object["rust"].as_u64().expect("a whole number");
    assert!(floor > 0 && floor.is_multiple_of(10), "floor {floor}");
}

#[test]
fn fixture_release_builds_share_the_unoptimised_profile() {
    use std::time::{SystemTime, UNIX_EPOCH};

    let nonce = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = env::temp_dir().join(format!("fixture profile {}-{nonce}", std::process::id()));
    crate::dirs::private_dir(&dir).unwrap();
    fs::create_dir(dir.join("examples")).unwrap();
    fs::write(
        dir.join("Cargo.toml"),
        "[package]\nname='openwiz-tests'\nversion='0.0.0'\nedition='2021'\n[workspace]\n",
    )
    .unwrap();
    fs::write(dir.join("examples/openwiz.rs"), "fn main() {}").unwrap();
    fs::write(
        dir.join("build.rs"),
        r#"
fn main() {
    let level = std::env::var("OPT_LEVEL").unwrap();
    let profile = std::env::var("PROFILE").unwrap();
    std::fs::write("observed", format!("{profile} {level}")).unwrap();
    panic!("stop before the runner starts tests");
}
"#,
    )
    .unwrap();
    assert!(
        Command::new(env!("CARGO"))
            .current_dir(&dir)
            .args(["generate-lockfile", "--offline"])
            .status()
            .unwrap()
            .success()
    );

    // comment-ok: Run just the build statements so parallel proofs never share a fake CLI directory.
    fn statements<'a>(source: &'a str, function: &str, first: &str) -> &'a str {
        let (_, source) = source.split_once(function).unwrap();
        let (source, _) = source.split_once("\n}").unwrap();
        let start = source.find(first).unwrap();
        source[start..].split_once("assert!(").unwrap().0
    }
    let p04b = statements(
        include_str!("../proof/p04b_source_diagnostics.rs"),
        "fn release_openwiz()",
        "let root =",
    );
    let p10 = statements(
        include_str!("../proof/p10_json_matches_text.rs"),
        "fn the_release_build_prints_schema_valid_json()",
        "let root =",
    );
    let fleet = statements(
        include_str!("../fleet/support.rs"),
        "fn openwiz_release()",
        "let target =",
    );
    let probe = dir.join("probe");
    fs::write(
        dir.join("probe.rs"),
        format!(
            r#"
use std::{{path::Path, process::Command}};
fn main() {{
    const ROOT: &str = ".";
    let site = std::env::args().nth(1).unwrap();
    let output = if site == "fleet" {{
        {fleet}
        build
    }} else if site == "p04b" {{
        {p04b}
        build
    }} else {{
        {p10}
        build
    }};
    eprint!("{{}}", String::from_utf8_lossy(&output.stderr));
    std::process::exit(output.status.code().unwrap());
}}
"#
        ),
    )
    .unwrap();
    assert!(
        Command::new("rustc")
            .current_dir(&dir)
            .env("CARGO_MANIFEST_DIR", dir.join("examples"))
            .env("CARGO_TARGET_TMPDIR", dir.join("target/tmp"))
            .args(["--edition=2021", "probe.rs", "-o", "probe"])
            .status()
            .unwrap()
            .success()
    );

    let mut profiles = Vec::new();
    for site in ["ci", "fleet", "p04b", "p10"] {
        let mut cmd = if site == "ci" {
            let mut sh = Command::new("sh");
            sh.arg(root().join("ci/rust-tests.sh"))
                .arg("--targets-only");
            sh
        } else {
            let mut rust = Command::new(&probe);
            rust.arg(site);
            rust
        };
        let out = cmd
            .current_dir(&dir)
            .env("CARGO", env!("CARGO"))
            .env("CARGO_TARGET_DIR", dir.join("target"))
            .env("CARGO_PROFILE_RELEASE_OPT_LEVEL", "3")
            .env("CARGO_PROFILE_DEV_OPT_LEVEL", "0")
            .env("CARGO_INCREMENTAL", "0")
            .output()
            .unwrap();
        let err = String::from_utf8_lossy(&out.stderr);
        assert!(
            out.status.code() == Some(101) && err.contains("stop before the runner starts tests"),
            "{site}: {err}"
        );
        let observed = dir.join("observed");
        profiles.push(fs::read_to_string(&observed).unwrap());
        fs::remove_file(observed).unwrap();
    }
    fs::remove_dir_all(dir).unwrap();
    assert_eq!(
        profiles,
        ["release 0", "debug 0", "release 0", "release 0"],
        "CI, fleet, p04b, p10"
    );
}
