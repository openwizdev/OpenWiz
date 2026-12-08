use super::{ROOT, Sandbox, place, schema};
use serde_json::{Value, json};
use std::{fs, path::Path, process::{Command, Output}, time::Instant};

const FLEET: &str = "docs/agents/fleet.md";
const SNAPSHOT: &str = "docs/agents/models-offered.json";

fn project() -> Sandbox {
    let sandbox = Sandbox::new();
    fs::remove_file(sandbox.0.join("bin/room-cli")).unwrap();
    fs::create_dir_all(sandbox.0.join("docs/agents")).unwrap();
    fs::copy(
        Path::new(ROOT).join("contracts/fixtures/models/one-table/fleet.md"),
        sandbox.0.join(FLEET),
    )
    .unwrap();
    sandbox
}

fn save_local_host(sandbox: &Sandbox) {
    let dir = sandbox.0.join("state/setup");
    fs::create_dir_all(&dir).unwrap();
    fs::write(
        dir.join("state.json"),
        json!({
            "schema": "openwiz.setup-state.v1",
            "revision": 1,
            "checks": {"started": 0, "committed": 0},
            "project": {
                "repository": "synthetic/demo",
                "host": "local",
                "operator": "synth",
                "service_issue": 1,
                "harness": "codex",
                "model": "gpt-6.2-sol",
                "effort": "medium"
            },
            "app": null,
            "observations": {},
            "operations": []
        })
        .to_string(),
    )
    .unwrap();
}

fn install_claude_trap(sandbox: &Sandbox) {
    place::place_script(
        &sandbox.0.join("bin/claude"),
        "#!/bin/sh\nprintf 'unexpected claude call\\n' >> \"$CP1_CALLS\"\nexit 99\n",
    );
}

fn install_codex_rpc(sandbox: &Sandbox, reply: &str) {
    let script = format!(
        "#!/bin/sh\n\
         if [ \"$1\" != \"app-server\" ] || [ \"$#\" -ne 1 ]; then\n\
           printf 'unexpected codex args: %s\\n' \"$*\" >> \"$CP1_CALLS\"\n\
           exit 98\n\
         fi\n\
         while IFS= read -r line; do\n\
           case \"$line\" in\n\
             *'\"method\":\"initialize\"'*) printf '{{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{{\"userAgent\":\"syn-codex\"}}}}\\n' ;;\n\
             *'\"method\":\"model/list\"'*) printf '%s\\n' '{reply}'; exit 0 ;;\n\
           esac\n\
         done\n"
    );
    place::place_script(&sandbox.0.join("bin/codex"), &script);
}

fn validate(value: &Value, contract: &str, definition: &str) {
    let mut doc: Value = serde_json::from_slice(
        &fs::read(Path::new(ROOT).join("contracts").join(contract)).unwrap(),
    )
    .unwrap();
    doc.as_object_mut().unwrap().remove("oneOf");
    doc["$ref"] = json!(format!("#/$defs/{definition}"));
    assert_eq!(schema::validate(&doc, value), Vec::<String>::new());
}

fn report(output: Output, code: i32, contract: &str, definition: &str) -> Value {
    assert_eq!(
        output.status.code(),
        Some(code),
        "stdout: {}\nstderr: {}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
    let value: Value = serde_json::from_slice(&output.stdout).unwrap();
    validate(&value, contract, definition);
    value
}

#[test]
fn codex_model_list_offers_every_reported_model_unknown_ids_and_fable() {
    let sandbox = project();
    save_local_host(&sandbox);
    install_claude_trap(&sandbox);
    let reply = json!({
        "jsonrpc": "2.0",
        "id": 2,
        "result": {
            "data": [
                {
                    "id": "gpt-6.2-sol",
                    "model": "gpt-6.2-sol",
                    "displayName": "Sol 6.2",
                    "supportedReasoningEfforts": [
                        {"reasoningEffort": "low"},
                        {"reasoningEffort": "medium"},
                        {"reasoningEffort": "high"},
                        {"reasoningEffort": "xhigh"}
                    ]
                },
                {
                    "id": "gpt-7.0-nova",
                    "model": "gpt-7.0-nova",
                    "supportedReasoningEfforts": [
                        {"reasoningEffort": "medium"},
                        {"reasoningEffort": "high"}
                    ]
                },
                {
                    "id": "syn-vendor/unseen-model-9",
                    "model": "syn-vendor/unseen-model-9",
                    "defaultReasoningEffort": "high"
                }
            ],
            "nextCursor": null
        }
    })
    .to_string();
    install_codex_rpc(&sandbox, &reply);

    let options = report(
        sandbox.run(&["models", "--json", "--host", "local"]),
        0,
        "new-thread.v1.schema.json",
        "options",
    );
    assert_eq!(options["source"], "local");
    let claude = options["harnesses"]
        .as_array()
        .unwrap()
        .iter()
        .find(|h| h["provider"] == "claude-code")
        .unwrap();
    let claude_models: Vec<&str> = claude["models"]
        .as_array()
        .unwrap()
        .iter()
        .map(|m| m["model"].as_str().unwrap())
        .collect();
    assert!(claude_models.contains(&"claude-opus-5-5"), "{claude}");
    assert!(claude_models.contains(&"claude-fable-1"), "{claude}");

    let codex = options["harnesses"]
        .as_array()
        .unwrap()
        .iter()
        .find(|h| h["provider"] == "codex")
        .unwrap();
    assert_eq!(
        codex["models"],
        json!([
            {"model": "gpt-6.2-sol", "efforts": ["low", "medium", "high", "xhigh"]},
            {"model": "gpt-7.0-nova", "efforts": ["medium", "high"]},
            {"model": "syn-vendor/unseen-model-9", "efforts": ["high"]}
        ])
    );

    let listed = report(
        sandbox.run(&["models", "list", "--save", "--json"]),
        0,
        "models.v1.schema.json",
        "list_report",
    );
    assert_eq!(listed["saved"], SNAPSHOT);
    assert_eq!(
        listed["offered"]["recommended"]["builder"]["choice"]["model"],
        "claude-opus-5-5"
    );
    assert_eq!(
        listed["offered"]["recommended"]["reviewer"]["choice"]["model"],
        "gpt-6.2-sol"
    );

    let set_unknown = report(
        sandbox.run(&[
            "models", "set", "--host", "local", "reviewer", "codex", "gpt-7.0-nova", "high",
            "--json",
        ]),
        0,
        "models.v1.schema.json",
        "set_report",
    );
    assert_eq!(set_unknown["outcome"], "changed");
    assert!(set_unknown.get("listed").is_none());
    assert_eq!(
        set_unknown["after"]["choice"]["names"]["model"],
        "gpt-7.0-nova"
    );

    let set_fable = report(
        sandbox.run(&[
            "models", "set", "--host", "local", "builder", "claude-code", "claude-fable-1", "high",
            "--json",
        ]),
        0,
        "models.v1.schema.json",
        "set_report",
    );
    assert_eq!(set_fable["outcome"], "changed");
    assert_eq!(set_fable["after"]["choice"]["names"]["model"], "Fable 1");
    assert!(!sandbox.0.join("calls").exists());
}

#[test]
fn failed_local_catalogue_reads_preserve_saved_snapshot_and_bound_runtime() {
    let before = fs::read(
        Path::new(ROOT).join("contracts/fixtures/models/list/models-offered.json"),
    )
    .unwrap();
    for (name, script) in [
        (
            "nonzero",
            "#!/bin/sh\nprintf 'SYNTHETIC_CODEX_SECRET\\n' >&2\nexit 99\n",
        ),
        (
            "malformed",
            "#!/bin/sh\nprintf 'not-json\\n'\nexit 0\n",
        ),
        (
            "empty-list",
            "#!/bin/sh\nprintf '{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"data\":[]}}\\n'\nexit 0\n",
        ),
    ] {
        let sandbox = project();
        save_local_host(&sandbox);
        place::place_script(&sandbox.0.join("bin/codex"), script);
        let saved = sandbox.0.join(SNAPSHOT);
        fs::write(&saved, &before).unwrap();

        let output = sandbox.run(&["models", "list", "--save", "--json"]);
        let listed = report(output, 13, "models.v1.schema.json", "list_report");
        assert_eq!(listed["saved"], Value::Null, "{name}");
        assert_eq!(fs::read(&saved).unwrap(), before, "{name}");
        assert!(!listed.to_string().contains("SYNTHETIC_CODEX_SECRET"), "{name}");
    }

    let partial = project();
    save_local_host(&partial);
    install_claude_trap(&partial);
    place::place_script(&partial.0.join("bin/codex"), "#!/bin/sh\nexit 1\n");
    let saved = partial.0.join(SNAPSHOT);
    fs::write(&saved, &before).unwrap();
    let listed = report(
        partial.run(&["models", "list", "--save", "--json"]),
        0,
        "models.v1.schema.json",
        "list_report",
    );
    assert_eq!(listed["saved"], Value::Null);
    assert_eq!(listed["offered"]["unavailable"][0]["harness"], "codex");
    assert_eq!(fs::read(&saved).unwrap(), before);

    let slow = project();
    save_local_host(&slow);
    place::place_script(&slow.0.join("bin/codex"), "#!/bin/sh\nexec sleep 30\n");
    let saved = slow.0.join(SNAPSHOT);
    fs::write(&saved, &before).unwrap();
    let started = Instant::now();
    let listed = report(
        slow.run(&["models", "list", "--save", "--json"]),
        13,
        "models.v1.schema.json",
        "list_report",
    );
    assert!(started.elapsed().as_secs() < 15);
    assert_eq!(listed["saved"], Value::Null);
    assert_eq!(fs::read(&saved).unwrap(), before);
}

#[test]
fn model_catalogue_tool_tests_pass() {
    let output = Command::new("python3")
        .args(["-I", "tools/model-catalogue/test_catalogue.py"])
        .current_dir(ROOT)
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "stdout: {}\nstderr: {}",
        String::from_utf8_lossy(&output.stdout),
        String::from_utf8_lossy(&output.stderr)
    );
}
