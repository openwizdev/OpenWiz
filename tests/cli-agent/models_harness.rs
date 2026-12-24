use super::{ROOT, Sandbox, place, schema};
use serde_json::{Value, json};
use std::{fs, path::Path, process::Command, time::Instant};

const FLEET: &str = "docs/agents/fleet.md";
const SNAPSHOT: &str = "docs/agents/models-offered.json";

fn local_sandbox() -> Sandbox {
    let sandbox = Sandbox::new();
    fs::remove_file(sandbox.0.join("bin/room-cli")).unwrap();
    fs::create_dir_all(sandbox.0.join("docs/agents")).unwrap();
    fs::copy(
        Path::new(ROOT).join("contracts/fixtures/models/one-table/fleet.md"),
        sandbox.0.join(FLEET),
    )
    .unwrap();
    let dir = sandbox.0.join("state/setup");
    fs::create_dir_all(&dir).unwrap();
    let state = r#"{"schema":"openwiz.setup-state.v1","revision":1,"checks":{"started":0,"committed":0},"app":null,"observations":{},"operations":[],"project":{"repository":"synthetic/demo","host":"local","operator":"synth","service_issue":1,"harness":"codex","model":"gpt-6.2-sol","effort":"medium"}}"#;
    fs::write(dir.join("state.json"), state).unwrap();
    sandbox
}

fn install_claude_trap(sandbox: &Sandbox) {
    place::place_script(
        &sandbox.0.join("bin/claude"),
        "#!/bin/sh\nprintf 'unexpected claude call\\n' >> \"$CP1_CALLS\"\nexit 99\n",
    );
}

fn install_codex_rpc(sandbox: &Sandbox, reply: &str) {
    let script = format!(
        "#!/bin/sh\n[ \"$1\" = \"app-server\" ] && [ \"$#\" -eq 1 ] || {{ printf 'bad\\n' >> \"$CP1_CALLS\"; exit 98; }}\n\
         while IFS= read -r l; do case \"$l\" in\n\
         *'\"method\":\"initialize\"'*) printf '{{\"jsonrpc\":\"2.0\",\"id\":1,\"result\":{{}}}}\\n' ;;\n\
         *'\"method\":\"model/list\"'*) printf '%s\\n' '{reply}'; exit 0 ;;\n\
         esac; done\n"
    );
    place::place_script(&sandbox.0.join("bin/codex"), &script);
}

fn report(sandbox: &Sandbox, args: &[&str], code: i32, contract: &str, def: &str) -> Value {
    let out = sandbox.run(args);
    assert_eq!(out.status.code(), Some(code), "{:?}", out.stderr);
    let value: Value = serde_json::from_slice(&out.stdout).unwrap();
    let path = Path::new(ROOT).join("contracts").join(contract);
    let mut doc: Value = serde_json::from_slice(&fs::read(path).unwrap()).unwrap();
    doc.as_object_mut().unwrap().remove("oneOf");
    doc["$ref"] = json!(format!("#/$defs/{def}"));
    assert_eq!(schema::validate(&doc, &value), Vec::<String>::new());
    value
}

#[test]
fn codex_model_list_offers_every_reported_model_unknown_ids_and_fable() {
    let sandbox = local_sandbox();
    install_claude_trap(&sandbox);
    let reply = r#"{"jsonrpc":"2.0","id":2,"result":{"data":[{"id":"gpt-6.2-sol","model":"gpt-6.2-sol","supportedReasoningEfforts":[{"reasoningEffort":"low"},{"reasoningEffort":"medium"},{"reasoningEffort":"high"},{"reasoningEffort":"xhigh"}]},{"id":"gpt-7.0-nova","model":"gpt-7.0-nova","supportedReasoningEfforts":[{"reasoningEffort":"medium"},{"reasoningEffort":"high"}]},{"id":"syn-vendor/unseen-model-9","defaultReasoningEffort":"high"}],"nextCursor":null}}"#;
    install_codex_rpc(&sandbox, reply);

    let opts = report(
        &sandbox,
        &["models", "--json", "--host", "local"],
        0,
        "new-thread.v1.schema.json",
        "options",
    );
    assert_eq!(opts["source"], "local");
    let harnesses = opts["harnesses"].as_array().unwrap();
    let claude = harnesses
        .iter()
        .find(|h| h["provider"] == "claude-code")
        .unwrap();
    let cmodels: Vec<_> = claude["models"]
        .as_array()
        .unwrap()
        .iter()
        .map(|m| m["model"].as_str().unwrap())
        .collect();
    assert!(cmodels.contains(&"claude-opus-5-5") && cmodels.contains(&"claude-fable-5-2"));
    let codex = harnesses.iter().find(|h| h["provider"] == "codex").unwrap();
    assert_eq!(
        codex["models"],
        json!([
            {"model": "gpt-6.2-sol", "efforts": ["low", "medium", "high", "xhigh"]},
            {"model": "gpt-7.0-nova", "efforts": ["medium", "high"]},
            {"model": "syn-vendor/unseen-model-9", "efforts": ["high"]}
        ])
    );

    let list_args = ["models", "list", "--save", "--json"];
    let listed = report(
        &sandbox,
        &list_args,
        0,
        "models.v1.schema.json",
        "list_report",
    );
    assert_eq!(listed["saved"], SNAPSHOT);
    let rec = &listed["offered"]["recommended"];
    assert_eq!(rec["builder"]["choice"]["model"], "claude-opus-5-5");
    assert_eq!(rec["reviewer"]["choice"]["model"], "gpt-6.2-sol");

    let u_args = [
        "models",
        "set",
        "--host",
        "local",
        "reviewer",
        "codex",
        "gpt-7.0-nova",
        "high",
        "--json",
    ];
    let set_u = report(&sandbox, &u_args, 0, "models.v1.schema.json", "set_report");
    assert_eq!(set_u["outcome"], "changed");
    assert!(set_u.get("listed").is_none());
    assert_eq!(set_u["after"]["choice"]["names"]["model"], "gpt-7.0-nova");

    let f_args = [
        "models",
        "set",
        "--host",
        "local",
        "builder",
        "claude-code",
        "claude-fable-5-2",
        "high",
        "--json",
    ];
    let set_f = report(&sandbox, &f_args, 0, "models.v1.schema.json", "set_report");
    assert_eq!(set_f["outcome"], "changed");
    assert_eq!(set_f["after"]["choice"]["names"]["model"], "Fable 5.2");
    assert!(!sandbox.0.join("calls").exists());
}

#[test]
fn failed_local_catalogue_reads_preserve_saved_snapshot_and_bound_runtime() {
    let path = Path::new(ROOT).join("contracts/fixtures/models/list/models-offered.json");
    let before = fs::read(path).unwrap();
    let list_args = ["models", "list", "--save", "--json"];
    for (name, script) in [
        (
            "nonzero",
            "#!/bin/sh\nprintf 'SYNTHETIC_CODEX_SECRET\\n' >&2\nexit 99\n",
        ),
        ("malformed", "#!/bin/sh\nprintf 'not-json\\n'\nexit 0\n"),
        (
            "empty",
            "#!/bin/sh\nprintf '{\"jsonrpc\":\"2.0\",\"id\":2,\"result\":{\"data\":[]}}\\n'\n",
        ),
    ] {
        let sandbox = local_sandbox();
        place::place_script(&sandbox.0.join("bin/codex"), script);
        let saved = sandbox.0.join(SNAPSHOT);
        fs::write(&saved, &before).unwrap();
        let listed = report(
            &sandbox,
            &list_args,
            13,
            "models.v1.schema.json",
            "list_report",
        );
        assert_eq!(listed["saved"], Value::Null, "{name}");
        assert_eq!(fs::read(&saved).unwrap(), before, "{name}");
        assert!(
            !listed.to_string().contains("SYNTHETIC_CODEX_SECRET"),
            "{name}"
        );
    }

    let partial = local_sandbox();
    install_claude_trap(&partial);
    place::place_script(&partial.0.join("bin/codex"), "#!/bin/sh\nexit 1\n");
    let saved = partial.0.join(SNAPSHOT);
    fs::write(&saved, &before).unwrap();
    let listed = report(
        &partial,
        &list_args,
        0,
        "models.v1.schema.json",
        "list_report",
    );
    assert_eq!(listed["saved"], Value::Null);
    assert_eq!(listed["offered"]["unavailable"][0]["harness"], "codex");
    assert_eq!(fs::read(&saved).unwrap(), before);

    let slow = local_sandbox();
    place::place_script(&slow.0.join("bin/codex"), "#!/bin/sh\nexec sleep 30\n");
    let saved = slow.0.join(SNAPSHOT);
    fs::write(&saved, &before).unwrap();
    let started = Instant::now();
    let listed = report(
        &slow,
        &list_args,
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
    let out = Command::new("python3")
        .args(["-I", "tools/model-catalogue/test_catalogue.py"])
        .current_dir(ROOT)
        .output()
        .unwrap();
    assert!(out.status.success(), "{:?}", out.stderr);
}
