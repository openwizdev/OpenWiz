use serde::{Deserialize, Deserializer};
use std::collections::BTreeMap;

#[derive(Deserialize)]
pub struct OfferedModels {
    schema: String,
    state: OfferedState,
    harnesses: Vec<Harness>,
}

#[derive(Deserialize)]
struct OfferedState {
    kind: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Harness {
    #[serde(rename = "harness")]
    _harness: String,
    provider: String,
    models: Vec<Model>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Model {
    model: String,
    efforts: Vec<String>,
}

#[derive(Default, Deserialize)]
struct Current {
    roles: BTreeMap<String, Role>,
    accounts: BTreeMap<String, Account>,
    drivers: BTreeMap<String, bool>,
}

#[derive(Deserialize, PartialEq)]
struct Account {
    harness: String,
    host: String,
    reserved: bool,
    profile: Option<Profile>,
}

#[derive(Deserialize, PartialEq)]
struct Profile {
    variable: String,
    folder: String,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Role {
    Choice(Choice),
    State(serde::de::IgnoredAny),
}

#[derive(Deserialize)]
struct Choice {
    #[serde(flatten)]
    primary: Pick,
    fallback: Vec<Pick>,
}

#[derive(Deserialize, PartialEq)]
struct Pick {
    harness: String,
    model: String,
    effort: String,
    account: String,
}

pub fn check<'de, D: Deserializer<'de> + Clone>(
    previous: Option<D>,
    document: D,
    offered: impl FnOnce() -> Option<OfferedModels>,
    installed: impl Fn(&str) -> bool,
) -> Result<(), &'static str> {
    super::read(document.clone())?;
    let shape = |_| "Invalid settings shape.";
    let proposed = Current::deserialize(document).map_err(shape)?;
    let previous = previous
        .map(Current::deserialize)
        .transpose()
        .map_err(shape)?
        .unwrap_or_default();
    if proposed.drivers.iter().any(|(driver, enabled)| {
        previous.drivers.get(driver) != Some(enabled) && !installed(driver)
    }) {
        return Err("A settings driver is not installed.");
    }
    let mut accounts = proposed
        .accounts
        .iter()
        .filter(|(label, account)| previous.accounts.get(*label) != Some(*account))
        .peekable();
    let mut picks = proposed
        .roles
        .iter()
        .flat_map(|(name, role)| changed_picks(previous.roles.get(name), role))
        .peekable();
    if accounts.peek().is_none() && picks.peek().is_none() {
        return Ok(());
    }
    let offered = offered()
        .filter(|snapshot| {
            snapshot.schema == "openwiz.models-offered.v1" && snapshot.state.kind == "offered"
        })
        .ok_or("Cannot read an offered models snapshot.")?;
    for (_, account) in accounts {
        if !offered
            .harnesses
            .iter()
            .any(|row| row.provider == account.harness)
        {
            return Err("Unknown harness in settings.");
        }
    }
    for pick in picks {
        if !offered.harnesses.iter().any(|harness| {
            harness.provider == pick.harness
                && harness
                    .models
                    .iter()
                    .any(|model| model.model == pick.model && model.efforts.contains(&pick.effort))
        }) {
            return Err("A settings model or effort is not offered by its harness.");
        }
    }
    Ok(())
}

fn changed_picks<'a>(
    previous: Option<&'a Role>,
    proposed: &'a Role,
) -> impl Iterator<Item = &'a Pick> {
    let previous = match previous {
        Some(Role::Choice(choice)) => Some(choice),
        _ => None,
    };
    let proposed = match proposed {
        Role::Choice(choice) => Some(choice),
        Role::State(_) => None,
    };
    proposed.into_iter().flat_map(move |choice| {
        let primary =
            Some(&choice.primary).filter(|pick| previous.is_none_or(|old| &old.primary != *pick));
        let fallback = choice
            .fallback
            .iter()
            .filter(move |pick| previous.is_none_or(|old| !old.fallback.contains(pick)));
        primary.into_iter().chain(fallback)
    })
}
