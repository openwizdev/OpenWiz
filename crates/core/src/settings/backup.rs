use serde::{Deserialize, Deserializer};

pub const BRANCH: &str = "openwiz/settings";
pub const FILE: &str = ".openwiz/settings.json";

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct BackupPlan {
    pub branch: &'static str,
    pub file: &'static str,
    pub message: String,
}

#[derive(Deserialize)]
struct VersionHeader {
    version: u64,
}

pub fn commit_message(version: u64, paths: &[&str]) -> Result<String, &'static str> {
    if version == 0 {
        return Err("Settings version must be positive.");
    }
    if paths.is_empty()
        || paths.iter().any(|path| {
            path.is_empty()
                || path
                    .chars()
                    .any(|c| c.is_control() || matches!(c, '\u{2028}' | '\u{2029}'))
        })
    {
        return Err("Settings backup requires valid changed paths.");
    }
    Ok(format!("settings v{version}: {}", paths.join(", ")))
}

pub fn plan(version: u64, paths: &[&str]) -> Result<BackupPlan, &'static str> {
    Ok(BackupPlan {
        branch: BRANCH,
        file: FILE,
        message: commit_message(version, paths)?,
    })
}

pub fn check_restore<'de, D: Deserializer<'de> + Clone>(
    document: D,
    exists: bool,
    force: bool,
) -> Result<u64, &'static str> {
    if exists && !force {
        return Err("Settings file already exists; pass --force to replace it.");
    }
    super::read(document.clone())?;
    let header = VersionHeader::deserialize(document).map_err(|_| "Invalid settings shape.")?;
    if header.version == 0 {
        return Err("Settings version must be positive.");
    }
    Ok(header.version)
}
