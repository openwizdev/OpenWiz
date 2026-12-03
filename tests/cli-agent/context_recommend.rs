use std::fs;

use serde_json::Value;

use super::context::{Home, fixtures};

#[test]
fn cw4_reports_golden_recommendations_with_stable_ids() {
    for name in ["full", "moved"] {
        let home = Home::new(name);
        let before = home.tree();
        let result = home.run(&["context", "--json"]);
        assert_eq!(result.status.code(), Some(0));
        let report: Value = serde_json::from_slice(&result.stdout).unwrap();
        let golden: Value = serde_json::from_slice(
            &fs::read(fixtures().join("reports").join(format!("{name}.json"))).unwrap(),
        )
        .unwrap();

        assert_eq!(home.tree(), before, "{name}: report must be read-only");
        assert_eq!(
            report["recommendations"], golden["recommendations"],
            "{name}: recommendations and their stable IDs"
        );
    }
}
