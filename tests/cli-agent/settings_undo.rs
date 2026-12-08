use super::{ROOT, Sandbox, discovered};
use serde_json::{Value, json};
use std::fs;
use std::path::{Path, PathBuf};
use std::process::Output;

fn file(home: &Sandbox) -> PathBuf {
    home.0.join(".openwiz/settings.json")
}

fn fixture(name: &str) -> Value {
    let path = Path::new(ROOT)
        .join("contracts/fixtures/settings/valid")
        .join(name);
    serde_json::from_slice(&fs::read(path).unwrap()).unwrap()
}

fn saved_versions() -> Value {
    let base = fixture("new-file-nothing-signed-in.json");
    let mut first = base.clone();
    let object = first.as_object_mut().unwrap();
    object.remove("schema");
    object.remove("history");
    let mut second = first.clone();
    second["version"] = json!(2);
    second["changed_at"] = json!("2001-01-03T04:05:06Z");
    second["changed_by"] = json!("Wiz chat");
    second["telemetry"] = json!(true);
    let mut third = second.clone();
    third["version"] = json!(3);
    third["changed_at"] = json!("2001-01-04T04:05:06Z");
    third["changed_by"] = json!("settings tab");
    third["channels"]["slack"] = json!(true);
    third["hosts"]["projects"]["syn-owner/syn.repo"] = json!(["local"]);
    let mut current = third.clone();
    current["schema"] = base["schema"].clone();
    current["version"] = json!(4);
    current["changed_at"] = json!("2001-01-05T04:05:06Z");
    current["updates"] = json!("auto-patches");
    current["history"] = json!([first, second, third]);
    current
}

fn home(document: &Value) -> Sandbox {
    let home = Sandbox::new();
    fs::create_dir_all(file(&home).parent().unwrap()).unwrap();
    fs::write(file(&home), serde_json::to_vec(document).unwrap()).unwrap();
    home
}

fn reply(output: &Output, exit: i32) -> Value {
    assert_eq!(output.status.code(), Some(exit));
    let answer: Value = serde_json::from_slice(&output.stdout).unwrap();
    let file = if matches!(exit, 1 | 2) {
        "cli.v1.schema.json"
    } else {
        "settings-cli.v1.schema.json"
    };
    let contract = fs::read(Path::new(ROOT).join("contracts").join(file)).unwrap();
    let schema: Value = serde_json::from_slice(&contract).unwrap();
    assert_eq!(
        super::schema::validate(&schema, &answer),
        Vec::<String>::new()
    );
    answer
}

fn run(home: &Sandbox, args: &[&str]) -> Output {
    let mut command = vec!["settings"];
    command.extend_from_slice(args);
    home.run(&command)
}

fn load(home: &Sandbox) -> Value {
    serde_json::from_slice(&fs::read(file(home)).unwrap()).unwrap()
}

#[test]
fn settings_undo_restores_existing_values_and_can_itself_be_undone() {
    let original = saved_versions();
    let home = home(&original);
    let before = fs::read(file(&home)).unwrap();
    let without_by = run(&home, &["undo", "--json"]);
    assert_eq!(reply(&without_by, 2)["error"]["kind"], "usage");
    assert_eq!(fs::read(file(&home)).unwrap(), before);

    let undo = run(&home, &["undo", "--by", "Wiz chat", "--json"]);
    assert_eq!(
        reply(&undo, 0),
        json!({"schema":"openwiz.settings-cli.v1","kind":"changed","version":5,"changes":[
            {"path":"updates","old":"auto-patches","new":"ask"}
        ]})
    );
    let after = load(&home);
    assert_eq!(after["version"], 5);
    assert_eq!(after["changed_by"], "Wiz chat");
    assert!(openwiz_core::settings::utc(
        after["changed_at"].as_str().unwrap()
    ));
    assert_eq!(after["updates"], "ask");
    for unchanged in [
        "roles",
        "accounts",
        "hosts",
        "keys",
        "telemetry",
        "channels",
    ] {
        assert_eq!(after[unchanged], original[unchanged], "{unchanged}");
    }
    let mut replaced = original.as_object().unwrap().clone();
    replaced.remove("schema");
    replaced.remove("history");
    assert_eq!(after["history"][3], Value::Object(replaced));

    let redo = run(&home, &["undo", "1", "--by", "settings tab"]);
    assert_eq!(redo.status.code(), Some(0));
    assert_eq!(
        redo.stdout,
        b"changed updates: \"ask\" -> \"auto-patches\"\nversion 6\n"
    );
    let restored = load(&home);
    assert_eq!(restored["updates"], "auto-patches");
    assert_eq!(restored["changed_by"], "settings tab");
    assert_eq!(restored["history"][4]["updates"], "ask");
    assert!(!home.0.join("calls").exists());
}

#[test]
fn settings_history_lists_adjacent_paths_newest_first_without_writing() {
    let original = saved_versions();
    let home = home(&original);
    let before = fs::read(file(&home)).unwrap();
    let output = run(&home, &["history", "--json"]);
    let entries = reply(&output, 0)["entries"].as_array().unwrap().clone();
    assert_eq!(entries.len(), 3);
    assert_eq!(
        entries[0],
        json!({
            "version":3,"changed_at":"2001-01-04T04:05:06Z","changed_by":"settings tab",
            "paths":["channels.slack",r"hosts.projects.syn-owner/syn\.repo"]
        })
    );
    let fixture = Path::new(ROOT).join("contracts/fixtures/settings-cli/valid/history.json");
    let expected: Value = serde_json::from_slice(&fs::read(fixture).unwrap()).unwrap();
    assert_eq!(entries[1], expected["entries"][0]);
    assert_eq!(entries[2]["version"], 1);
    assert_eq!(entries[2]["paths"], json!([]));
    let text = run(&home, &["history"]);
    assert_eq!(text.status.code(), Some(0));
    let lines: Vec<Value> = String::from_utf8(text.stdout)
        .unwrap()
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert_eq!(lines, entries);
    assert_eq!(fs::read(file(&home)).unwrap(), before);
    assert!(!home.0.join(".openwiz/settings.lock").exists());
}

#[test]
fn settings_undo_refuses_outside_retention_and_keeps_ten_versions_after_writing() {
    let initial = fixture("ten-history.json");
    let home = home(&initial);
    let before = fs::read(file(&home)).unwrap();
    let refused = run(&home, &["undo", "11", "--by", "Wiz chat", "--json"]);
    assert_eq!(reply(&refused, 5)["kind"], "refused");
    assert_eq!(String::from_utf8_lossy(&refused.stderr).lines().count(), 1);
    assert_eq!(fs::read(file(&home)).unwrap(), before);
    let undo = run(&home, &["undo", "10", "--by", "Wiz chat", "--json"]);
    assert_eq!(reply(&undo, 0)["version"], 13);
    assert_eq!(load(&home)["history"].as_array().unwrap().len(), 10);
    let listed = reply(&run(&home, &["history", "--json"]), 0);
    let versions: Vec<u64> = listed["entries"]
        .as_array()
        .unwrap()
        .iter()
        .map(|entry| entry["version"].as_u64().unwrap())
        .collect();
    assert_eq!(versions, (3..=12).rev().collect::<Vec<_>>());
    assert_eq!(listed["entries"][9]["paths"], json!([]));
}

#[test]
fn settings_undo_three_steps_retries_after_failed_reads() {
    let initial = saved_versions();
    let home = home(&initial);
    let path = file(&home);
    let previous = home.0.join(".openwiz/held-settings.json");
    let bytes = fs::read(&path).unwrap();
    fs::rename(&path, &previous).unwrap();
    fs::create_dir(&path).unwrap();
    for args in [
        &["history", "--json"][..],
        &["undo", "3", "--by", "Wiz chat", "--json"],
    ] {
        assert_eq!(reply(&run(&home, args), 1)["error"]["kind"], "read_failed");
    }
    assert!(path.is_dir());
    assert_eq!(fs::read(&previous).unwrap(), bytes);
    fs::remove_dir(&path).unwrap();
    fs::rename(previous, path).unwrap();
    let recovered = run(&home, &["history", "--json"]);
    assert_eq!(reply(&recovered, 0)["entries"][0]["version"], 3);
    let undo = run(&home, &["undo", "3", "--by", "Wiz chat", "--json"]);
    assert_eq!(
        reply(&undo, 0)["changes"],
        json!([
            {"path":"channels.slack","old":true,"new":false},
            {"path":r"hosts.projects.syn-owner/syn\.repo","old":["local"],"new":null},
            {"path":"telemetry","old":true,"new":false},
            {"path":"updates","old":"auto-patches","new":"ask"},
        ])
    );
    let after = load(&home);
    assert_eq!(after["history"][3]["version"], 4);
    assert_eq!(after["drivers"], initial["drivers"]);
    assert_eq!(after["keys"], initial["keys"]);
}

#[test]
fn settings_undo_and_history_are_discoverable() {
    let catalogue = discovered();
    let commands = catalogue["commands"].as_array().unwrap();
    for (name, argv) in [("settings.undo", "undo"), ("settings.history", "history")] {
        let rows: Vec<_> = commands.iter().filter(|row| row["name"] == name).collect();
        assert_eq!(rows.len(), 1, "{name}");
        assert_eq!(rows[0]["argv"], json!(["settings", argv]));
    }
}
