use serde::Deserializer;

use super::{OfferedModels, check};

#[derive(Clone, Copy)]
pub enum ChangedBy {
    SettingsTab,
    WizChat,
}

impl ChangedBy {
    pub fn parse(value: &str) -> Option<Self> {
        match value {
            "settings tab" => Some(Self::SettingsTab),
            "Wiz chat" => Some(Self::WizChat),
            _ => None,
        }
    }

    pub fn as_str(self) -> &'static str {
        match self {
            Self::SettingsTab => "settings tab",
            Self::WizChat => "Wiz chat",
        }
    }
}

pub fn next_version<T>(
    version: u64,
    mut history: Vec<T>,
    previous: T,
) -> Result<(u64, Vec<T>), &'static str> {
    let version = version
        .checked_add(1)
        .ok_or("Settings version is exhausted.")?;
    history.push(previous);
    if history.len() > 10 {
        history.drain(..history.len() - 10);
    }
    Ok((version, history))
}

pub enum WriteError<E> {
    Refused(&'static str),
    Publish(E),
    Backup(E),
}

pub fn write_checked<'de, D: Deserializer<'de> + Clone, E>(
    previous: Option<D>,
    document: D,
    offered: impl FnOnce() -> Option<OfferedModels>,
    installed: impl Fn(&str) -> bool,
    publish: impl FnOnce() -> Result<(), E>,
    backup: impl FnOnce(&super::BackupPlan) -> Result<(), E>,
    change: (u64, &[&str]),
) -> Result<(), WriteError<E>> {
    check(previous, document, offered, installed).map_err(WriteError::Refused)?;
    let plan = super::backup_plan(change.0, change.1).map_err(WriteError::Refused)?;
    publish().map_err(WriteError::Publish)?;
    backup(&plan).map_err(WriteError::Backup)
}
