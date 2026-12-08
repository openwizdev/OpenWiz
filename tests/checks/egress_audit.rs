#[test]
fn egress_audit_fixtures_and_inventory_pass() {
    for script in [
        "tools/egress-audit/test_audit.py",
        "tools/egress-audit/audit.py",
    ] {
        let result = std::process::Command::new("python3")
            .args(["-I", "-B", script])
            .current_dir(concat!(env!("CARGO_MANIFEST_DIR"), "/.."))
            .output()
            .expect("run the offline egress audit");
        assert!(
            result.status.success(),
            "{script} failed: {}{}",
            String::from_utf8_lossy(&result.stdout),
            String::from_utf8_lossy(&result.stderr)
        );
        print!("{}", String::from_utf8_lossy(&result.stdout));
    }
}
