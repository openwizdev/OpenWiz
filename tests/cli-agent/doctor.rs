use crate::{Sandbox, discovered};

#[test]
fn command_stub() {
    let sandbox = Sandbox::new();
    let output = sandbox.run(&["doctor"]);
    assert_eq!(
        output.status.code(),
        Some(2),
        "catches: doctor succeeds before implementation"
    );
    assert!(output.stdout.is_empty());
    assert_eq!(output.stderr, b"openwiz doctor: not built yet\n");
    assert!(!sandbox.0.join("calls").exists());
    assert!(!sandbox.0.join("state").exists());
    let catalogue = discovered();
    let row = catalogue["commands"]
        .as_array()
        .unwrap()
        .iter()
        .find(|r| r["name"] == "doctor")
        .unwrap();
    assert_eq!(row["argv"], serde_json::json!(["doctor"]));
    assert_eq!(row["aliases"], serde_json::json!([]));
    assert_eq!(row["exits"][0]["code"], 2);
}
