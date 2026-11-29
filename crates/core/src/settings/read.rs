use crate::models::{Family, is_id, is_model_id};
use serde::de::{MapAccess, Visitor, value::MapAccessDeserializer};
use serde::{Deserialize, Deserializer};
use std::collections::BTreeMap;
use std::marker::PhantomData;
use std::ops::Deref;

#[derive(PartialEq, Eq, PartialOrd, Ord)]
struct Object<T>(T);

impl<'de, T: Deserialize<'de>> Deserialize<'de> for Object<T> {
    fn deserialize<D: Deserializer<'de>>(input: D) -> Result<Self, D::Error> {
        struct ObjectVisitor<T>(PhantomData<T>);

        impl<'de, T: Deserialize<'de>> Visitor<'de> for ObjectVisitor<T> {
            type Value = Object<T>;

            fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
                formatter.write_str("a settings object")
            }

            fn visit_map<M: MapAccess<'de>>(self, map: M) -> Result<Self::Value, M::Error> {
                T::deserialize(MapAccessDeserializer::new(map)).map(Object)
            }
        }

        input.deserialize_map(ObjectVisitor(PhantomData))
    }
}

impl<T> Deref for Object<T> {
    type Target = T;

    fn deref(&self) -> &Self::Target {
        &self.0
    }
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Document {
    schema: String,
    history: Vec<Object<Snapshot>>,
    #[serde(flatten)]
    current: Snapshot,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Snapshot {
    roles: Object<Roles>,
    accounts: BTreeMap<String, Object<Account>>,
    hosts: Object<Hosts>,
    drivers: BTreeMap<String, bool>,
    budgets: BTreeMap<String, Object<Budget>>,
    keys: BTreeMap<String, Object<Key>>,
    channels: BTreeMap<String, bool>,
    #[serde(rename = "telemetry")]
    _telemetry: bool,
    updates: String,
    version: u64,
    changed_at: String,
    changed_by: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Roles {
    orchestrator: Role,
    builder: Role,
    fixer: Role,
    reviewer: Role,
    small_builder: Role,
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Role {
    Choice(Object<Choice>),
    State(String),
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Choice {
    #[serde(flatten)]
    first: Pick,
    fallback: Vec<Object<Pick>>,
}

#[derive(Deserialize, PartialEq, Eq, PartialOrd, Ord)]
#[serde(deny_unknown_fields)]
struct Pick {
    harness: String,
    model: String,
    effort: String,
    account: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Account {
    harness: String,
    host: String,
    reserved: bool,
    #[serde(default, deserialize_with = "profile")]
    profile: Option<Object<Profile>>,
}

fn profile<'de, D: Deserializer<'de>>(input: D) -> Result<Option<Object<Profile>>, D::Error> {
    Object::deserialize(input).map(Some)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Profile {
    variable: String,
    folder: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Hosts {
    home: Object<Home>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    overflow: Option<Object<Overflow>>,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    max_agents: Option<u64>,
    projects: BTreeMap<String, Vec<String>>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Home {
    orchestrator: String,
    builder: String,
    reviewer: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Overflow {
    serves: String,
    host: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Budget {
    amount: f64,
    unit: String,
    by: String,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Key {
    store: String,
    entry: String,
    opt_in: bool,
    on: bool,
    #[serde(deserialize_with = "Deserialize::deserialize")]
    set_at: Option<String>,
}

pub fn read<'de, D: Deserializer<'de>>(input: D) -> Result<(), &'static str> {
    let Object(doc) =
        Object::<Document>::deserialize(input).map_err(|_| "Invalid settings shape.")?;
    if doc.schema != "openwiz.settings.v1" {
        return Err("Invalid settings schema.");
    }
    let version = doc.current.version;
    let want = version.saturating_sub(10).max(1)..version;
    if !want.eq(doc.history.iter().map(|previous| previous.version)) {
        return Err("Settings history must contain the preceding versions in order.");
    }
    check_snapshot(&doc.current)?;
    for previous in &doc.history {
        check_snapshot(previous)?;
    }
    Ok(())
}

fn check_snapshot(doc: &Snapshot) -> Result<(), &'static str> {
    if doc.version == 0
        || !utc(&doc.changed_at)
        || !matches!(doc.updates.as_str(), "ask" | "auto-patches")
        || !matches!(
            doc.changed_by.as_str(),
            "settings tab" | "Wiz chat" | "fill"
        )
    {
        return Err("Invalid settings version metadata.");
    }
    for (name, account) in &doc.accounts {
        if !label(name)
            || !id(&account.harness)
            || !host(&account.host)
            || account.profile.as_ref().is_some_and(|p| !valid_profile(p))
        {
            return Err("Invalid settings account.");
        }
    }
    check_roles(&doc.roles, &doc.accounts)?;
    check_hosts(&doc.hosts, &doc.drivers)?;
    if doc.channels.get("t3") != Some(&true) || !doc.channels.keys().all(|name| host(name)) {
        return Err("Invalid settings channels.");
    }
    if !doc
        .budgets
        .iter()
        .all(|(name, budget)| valid_budget(name, budget))
    {
        return Err("Invalid settings budget.");
    }
    if !doc.keys.iter().all(|(name, key)| valid_key(name, key)) {
        return Err("Invalid settings key metadata.");
    }
    Ok(())
}

fn check_roles(
    roles: &Roles,
    accounts: &BTreeMap<String, Object<Account>>,
) -> Result<(), &'static str> {
    let builder = match &roles.builder {
        Role::Choice(choice) => Family::of(&choice.first.harness),
        Role::State(_) => None,
    };
    for (role, extra_state, review) in [
        (&roles.orchestrator, "", false),
        (&roles.builder, "", false),
        (&roles.fixer, "follows builder", false),
        (&roles.reviewer, "waits", true),
        (&roles.small_builder, "follows builder", false),
    ] {
        match role {
            Role::State(state)
                if state == "not set" || (!extra_state.is_empty() && state == extra_state) => {}
            Role::State(_) => return Err("Invalid settings role state."),
            Role::Choice(choice) => {
                let mut seen = std::collections::BTreeSet::new();
                for fallback in &choice.fallback {
                    if !seen.insert(fallback) {
                        return Err("Repeated settings fallback.");
                    }
                }
                for pick in
                    std::iter::once(&choice.first).chain(choice.fallback.iter().map(|pick| &pick.0))
                {
                    if !id(&pick.harness)
                        || !is_model_id(&pick.model)
                        || !safe(&pick.model)
                        || !id(&pick.effort)
                    {
                        return Err("Invalid settings role choice.");
                    }
                    if accounts
                        .get(&pick.account)
                        .is_none_or(|a| a.reserved || a.harness != pick.harness)
                    {
                        return Err("Settings role requires a matching, unreserved account.");
                    }
                    if let Some(family) = builder
                        && review
                        && Family::of(&pick.harness) == Some(family)
                    {
                        return Err(match family {
                            Family::Claude => {
                                "The Reviewer can't be a Claude model while the Builder is one: reviews must be cross-family (ADR 0008)."
                            }
                            Family::Gpt => {
                                "The Reviewer can't be a GPT model while the Builder is one: reviews must be cross-family (ADR 0008)."
                            }
                        });
                    }
                }
            }
        }
    }
    Ok(())
}

fn check_hosts(hosts: &Hosts, drivers: &BTreeMap<String, bool>) -> Result<(), &'static str> {
    let on = |name: &str| drivers.get(name) == Some(&true);
    if !drivers.contains_key("local")
        || !drivers.keys().all(|name| host(name))
        || hosts.max_agents == Some(0)
        || ![
            &hosts.home.orchestrator,
            &hosts.home.builder,
            &hosts.home.reviewer,
        ]
        .into_iter()
        .all(|name| on(name))
        || hosts
            .overflow
            .as_ref()
            .is_some_and(|o| o.serves != "builder" || !on(&o.host))
    {
        return Err("Settings hosts require turned-on drivers and builder-only overflow.");
    }
    for (project, line) in &hosts.projects {
        let unique = line.iter().collect::<std::collections::BTreeSet<_>>();
        if !project_id(project)
            || line.is_empty()
            || unique.len() != line.len()
            || !line.iter().all(|name| on(name))
        {
            return Err("Invalid settings project hosts.");
        }
    }
    Ok(())
}

fn id(text: &str) -> bool {
    is_id(text) && safe(text)
}

fn label(text: &str) -> bool {
    (1..=32).contains(&text.len())
        && text
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
        && safe(text)
}

fn host(text: &str) -> bool {
    text.len() <= 40
        && text.split('-').all(|part| {
            !part.is_empty()
                && part
                    .bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        })
        && safe(text)
}

fn project_id(text: &str) -> bool {
    text.split_once('/').is_some_and(|(owner, repo)| {
        !owner.is_empty()
            && owner.bytes().filter(|&b| b != b'-').count() <= 39
            && owner
                .split('-')
                .all(|part| !part.is_empty() && part.bytes().all(|b| b.is_ascii_alphanumeric()))
            && repo.len() <= 100
            && is_id(repo)
            && safe(text)
    })
}

fn valid_profile(profile: &Profile) -> bool {
    let var = profile.variable.as_bytes();
    var.first().is_some_and(u8::is_ascii_uppercase)
        && var.len() <= 64
        && var
            .iter()
            .all(|b| b.is_ascii_uppercase() || b.is_ascii_digit() || *b == b'_')
        && safe(&profile.variable)
        && profile.folder.len() <= 200
        && profile.folder.strip_prefix("~/").is_some_and(|path| {
            path.split('/')
                .all(|part| is_id(part) && !matches!(part, "." | ".."))
        })
        && safe(&profile.folder)
}

fn valid_budget(name: &str, budget: &Budget) -> bool {
    let parts: Vec<_> = name.split(':').collect();
    matches!(parts.as_slice(), [driver, lane, account] if host(driver) && id(lane) && label(account))
        && name.len() <= 120
        && safe(name)
        && budget.amount.is_finite()
        && budget.amount > 0.0
        && match budget.unit.as_str() {
            "percent" => budget.amount <= 100.0,
            "credits" | "seconds" | "dollars" => true,
            _ => false,
        }
        && utc(&budget.by)
}

fn valid_key(name: &str, key: &Key) -> bool {
    label(name)
        && matches!(
            key.store.as_str(),
            "token-service-key"
                | "boat-env"
                | "macos-keychain"
                | "linux-secret-service"
                | "env-file"
                | "cloudroom-secret"
        )
        && (1..=128).contains(&key.entry.len())
        && key
            .entry
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b"._:/-".contains(&b))
        && !key.entry.starts_with('/')
        && !key.entry.split('/').any(|part| matches!(part, "." | ".."))
        && safe(&key.entry)
        && (key.opt_in || key.on)
        && key.set_at.as_deref().is_none_or(utc)
}

pub fn utc(text: &str) -> bool {
    text.len() == 20
        && text
            .bytes()
            .zip(b"0000-00-00T00:00:00Z")
            .all(|(actual, expected)| {
                if *expected == b'0' {
                    actual.is_ascii_digit()
                } else {
                    actual == *expected
                }
            })
}

fn safe(text: &str) -> bool {
    fn word(b: u8) -> bool {
        b.is_ascii_alphanumeric() || b == b'_' || b == b'-'
    }
    if [
        "github_pat_",
        "glpat-",
        "xoxa-",
        "xoxb-",
        "xoxp-",
        "xoxr-",
        "xoxs-",
        "-----BEGIN",
    ]
    .iter()
    .any(|prefix| text.contains(prefix))
    {
        return false;
    }
    if text
        .match_indices("sk-")
        .any(|(i, _)| text[i + 3..].bytes().take_while(|&b| word(b)).count() >= 16)
        || ["ghp_", "gho_", "ghu_", "ghs_", "ghr_"]
            .iter()
            .any(|prefix| {
                text.match_indices(prefix).any(|(i, _)| {
                    text[i + prefix.len()..]
                        .bytes()
                        .take_while(u8::is_ascii_alphanumeric)
                        .count()
                        >= 16
                })
            })
        || text.match_indices("AKIA").any(|(i, _)| {
            text[i + 4..]
                .bytes()
                .take(16)
                .filter(|b| b.is_ascii_uppercase() || b.is_ascii_digit())
                .count()
                == 16
        })
        || text
            .match_indices("AIza")
            .any(|(i, _)| text[i + 4..].bytes().take_while(|&b| word(b)).count() >= 20)
        || text.match_indices("eyJ").any(|(i, _)| {
            text[i + 3..]
                .split_once('.')
                .is_some_and(|(part, _)| part.len() >= 8 && part.bytes().all(word))
        })
    {
        return false;
    }
    !text
        .split(|c: char| !(c.is_ascii_alphanumeric() || "-_+=".contains(c)))
        .any(|run| {
            run.len() >= 40
                && run.split(['-', '_']).any(|part| {
                    part.len() >= 24
                        || part
                            .bytes()
                            .skip_while(|b| !b.is_ascii_lowercase())
                            .any(|b| b.is_ascii_uppercase())
                })
        })
}
