use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;

use serde_json::{Value, json};

use super::{ROOT, Sandbox, discovered, schema};

fn load_market_schema() -> Value {
    let text = fs::read_to_string(Path::new(ROOT).join("contracts/market.v1.schema.json"))
        .expect("market schema");
    serde_json::from_str(&text).expect("market schema JSON")
}

fn load_fixture(name: &str) -> Value {
    let text = fs::read_to_string(
        Path::new(ROOT)
            .join("contracts/fixtures/market")
            .join(name),
    )
    .expect("market fixture");
    serde_json::from_str(&text).expect("market fixture JSON")
}

#[test]
fn market_schema_lints_and_validates_contract_fixtures() {
    let market_schema = load_market_schema();
    assert_eq!(schema::lint(&market_schema), Vec::<String>::new());

    for name in [
        "search-verified-first.json",
        "search-listed-not-installable.json",
        "search-timeout-unknown.json",
    ] {
        let fixture = load_fixture(name);
        assert_eq!(
            schema::validate(&market_schema, &fixture),
            Vec::<String>::new(),
            "fixture {name} failed schema validation"
        );
    }

    let verified_first = load_fixture("search-verified-first.json");
    let hits = verified_first["hits"].as_array().unwrap();
    let first_listed = hits
        .iter()
        .position(|h| h["status"] == "listed")
        .expect("listed hit in fixture");
    assert!(
        hits[..first_listed]
            .iter()
            .all(|h| h["status"] == "verified"),
        "verified listings must rank before listed ones"
    );

    let listed = load_fixture("search-listed-not-installable.json");
    let mut bad_listed = listed.clone();
    bad_listed["hits"][0]["installable"] = json!(true);
    assert!(
        !schema::validate(&market_schema, &bad_listed).is_empty(),
        "schema must reject a listed hit marked installable"
    );

    let timeout = load_fixture("search-timeout-unknown.json");
    assert_eq!(timeout["state"], "unknown");
    assert!(timeout["hits"].is_null());
    let mut bad_timeout = timeout.clone();
    bad_timeout["hits"] = json!([]);
    assert!(
        !schema::validate(&market_schema, &bad_timeout).is_empty(),
        "schema must reject unknown timeout returning zero results"
    );

    let mut bad_complete = listed.clone();
    bad_complete["hits"] = Value::Null;
    assert!(
        !schema::validate(&market_schema, &bad_complete).is_empty(),
        "schema must reject complete state with null hits"
    );

    let mut bad_gh = verified_first.clone();
    bad_gh["hits"][0]["local_fit"]["github_backed"] = json!(false);
    bad_gh["hits"][0]["local_fit"]["github_signed_in"] = json!("yes");
    assert!(
        !schema::validate(&market_schema, &bad_gh).is_empty(),
        "schema must reject github_signed_in when github_backed is false"
    );
}

#[test]
fn market_search_is_in_help_agent_and_cli_help() {
    let catalogue = discovered();
    let commands = catalogue["commands"].as_array().unwrap();
    let entry = commands
        .iter()
        .find(|c| c["name"] == "market.search")
        .expect("help --agent must list market.search");
    assert_eq!(entry["argv"], json!(["market", "search"]));
    assert_eq!(entry["flags"], json!(["--json", "--help"]));
    assert_eq!(entry["results"][0]["schema"], "openwiz.market.v1");
    assert_eq!(
        entry["results"][0]["reference"],
        "contracts/market.v1.schema.json#/$defs/search_report"
    );

    let sandbox = Sandbox::new();
    let help = sandbox.run(&["--help"]);
    assert_eq!(help.status.code(), Some(0));
    let text = String::from_utf8(help.stdout).unwrap();
    assert!(
        text.contains("openwiz market search <need> [--json]"),
        "help missing market search usage: {text}"
    );
}

#[test]
fn market_search_help_and_usage_errors_keep_cli_contract() {
    let sandbox = Sandbox::new();

    let help = sandbox.run(&["market", "search", "--help"]);
    assert_eq!(help.status.code(), Some(0));
    let help_text = String::from_utf8(help.stdout).unwrap();
    assert!(help_text.contains("market search <need> [--json]"));

    let help_json = sandbox.run(&["market", "search", "--help", "--json"]);
    assert_eq!(help_json.status.code(), Some(0));
    let help_doc: Value = serde_json::from_slice(&help_json.stdout).unwrap();
    assert_eq!(help_doc["schema"], "openwiz.cli-help.v1");

    for bad in [
        &["market"][..],
        &["market", "search"][..],
        &["market", "search", "   "][..],
        &["market", "search", "review", "extra"][..],
        &["market", "search", "review", "--bogus"][..],
        &["market", "search", "review", "--json", "--json"][..],
    ] {
        let out = sandbox.run(bad);
        assert_eq!(out.status.code(), Some(2), "expected exit 2 for {bad:?}");
        if !bad.contains(&"--json") {
            assert!(out.stdout.is_empty(), "text usage error wrote stdout for {bad:?}");
        }
    }

    let bad_json = sandbox.run(&["market", "search", "--json"]);
    assert_eq!(bad_json.status.code(), Some(2));
    let err_doc: Value = serde_json::from_slice(&bad_json.stdout).unwrap();
    assert_eq!(err_doc["schema"], "openwiz.cli-error.v1");
    assert!(!sandbox.0.join("calls").exists());
}

#[test]
fn market_search_cli_help_never_opens_planted_token_file() {
    let sandbox = Sandbox::new();
    let home = sandbox.0.join("home");
    fs::create_dir_all(home.join(".config/gh")).unwrap();
    let planted = home.join(".openwiz-token");
    fs::write(&planted, "SYNTHETIC_PLANTED_TOKEN\n").unwrap();
    fs::set_permissions(&planted, fs::Permissions::from_mode(0o000)).unwrap();

    let out = sandbox.run(&["market", "search", "--help"]);
    assert_eq!(out.status.code(), Some(0));
    assert!(!sandbox.0.join("calls").exists());
    fs::set_permissions(&planted, fs::Permissions::from_mode(0o600)).unwrap();
    assert_eq!(fs::read_to_string(&planted).unwrap(), "SYNTHETIC_PLANTED_TOKEN\n");
}
