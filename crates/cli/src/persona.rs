use std::fmt;

use serde_json::{Map, Value};

use crate::json_once;

pub const SCHEMA: &str = "openwiz.persona.v1";

const PERSONA_FIELDS: [&str; 12] = [
    "schema",
    "id",
    "name",
    "family",
    "vibe",
    "tone",
    "vocabulary",
    "greeting",
    "sign_off",
    "error_style",
    "docs_tone",
    "speech",
];
const SPEECH_FIELDS: [&str; 2] = ["voice_id", "pace"];
const FRAMING_PREFIX: &str = "[Persona] ";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Family {
    FilmAi,
    Character,
    Pro,
    Fun,
}

impl Family {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::FilmAi => "film-ai",
            Self::Character => "character",
            Self::Pro => "pro",
            Self::Fun => "fun",
        }
    }

    fn parse(raw: &str) -> Option<Self> {
        match raw {
            "film-ai" => Some(Self::FilmAi),
            "character" => Some(Self::Character),
            "pro" => Some(Self::Pro),
            "fun" => Some(Self::Fun),
            _ => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Speech {
    voice_id: String,
    pace: f64,
}

impl Speech {
    pub fn voice_id(&self) -> &str {
        &self.voice_id
    }

    pub fn pace(&self) -> f64 {
        self.pace
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Persona {
    id: String,
    name: String,
    family: Family,
    vibe: String,
    tone: String,
    vocabulary: Vec<String>,
    greeting: String,
    sign_off: String,
    error_style: String,
    docs_tone: String,
    speech: Speech,
}

impl Persona {
    pub fn from_json_bytes(bytes: &[u8]) -> Result<Self, PersonaError> {
        let value = json_once::parse(bytes, false)
            .map_err(|err| PersonaError::InvalidJson(err.to_string()))?;
        Self::from_value(&value)
    }

    pub fn from_json_str(text: &str) -> Result<Self, PersonaError> {
        Self::from_json_bytes(text.as_bytes())
    }

    pub fn from_value(value: &Value) -> Result<Self, PersonaError> {
        let obj = value
            .as_object()
            .ok_or(PersonaError::NotAnObject("persona"))?;
        reject_unknown_fields(obj, &PERSONA_FIELDS, None)?;

        if require_str(obj, "schema")? != SCHEMA {
            return Err(invalid("schema", "must equal openwiz.persona.v1"));
        }
        let id = require_str(obj, "id")?;
        if !is_valid_id(id) {
            return Err(invalid("id", "must be a lowercase alphanumeric slug"));
        }
        let family = Family::parse(require_str(obj, "family")?)
            .ok_or_else(|| invalid("family", "must be film-ai, character, pro or fun"))?;

        Ok(Self {
            id: id.to_owned(),
            name: require_text(obj, "name")?.to_owned(),
            family,
            vibe: require_text(obj, "vibe")?.to_owned(),
            tone: require_text(obj, "tone")?.to_owned(),
            vocabulary: require_vocabulary(obj)?,
            greeting: require_line(obj, "greeting")?.to_owned(),
            sign_off: require_line(obj, "sign_off")?.to_owned(),
            error_style: require_text(obj, "error_style")?.to_owned(),
            docs_tone: require_text(obj, "docs_tone")?.to_owned(),
            speech: require_speech(obj)?,
        })
    }

    pub fn id(&self) -> &str {
        &self.id
    }
    pub fn name(&self) -> &str {
        &self.name
    }
    pub fn family(&self) -> Family {
        self.family
    }
    pub fn vibe(&self) -> &str {
        &self.vibe
    }
    pub fn tone(&self) -> &str {
        &self.tone
    }
    pub fn vocabulary(&self) -> &[String] {
        &self.vocabulary
    }
    pub fn greeting(&self) -> &str {
        &self.greeting
    }
    pub fn sign_off(&self) -> &str {
        &self.sign_off
    }
    pub fn error_style(&self) -> &str {
        &self.error_style
    }
    pub fn docs_tone(&self) -> &str {
        &self.docs_tone
    }
    pub fn speech(&self) -> &Speech {
        &self.speech
    }

    pub fn framing_for(&self, surface: Surface) -> Framing<'_> {
        let before = match surface {
            Surface::Message => self.greeting.as_str(),
            Surface::Error => self.error_style.as_str(),
            Surface::Help if self.greeting.is_empty() => self.docs_tone.as_str(),
            Surface::Help => self.greeting.as_str(),
        };
        Framing {
            before,
            after: self.sign_off.as_str(),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Surface {
    Message,
    Error,
    Help,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct MessageParts<'a> {
    pub facts: &'a str,
    pub next_command: &'a str,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Framing<'a> {
    pub before: &'a str,
    pub after: &'a str,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RenderMode {
    Styled,
    PlainFallback,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Rendered {
    pub text: String,
    pub mode: RenderMode,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PersonaError {
    InvalidJson(String),
    NotAnObject(&'static str),
    MissingField(&'static str),
    UnknownField(String),
    InvalidField {
        field: &'static str,
        reason: &'static str,
    },
}

impl fmt::Display for PersonaError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::InvalidJson(err) => write!(f, "invalid persona JSON: {err}"),
            Self::NotAnObject(field) => write!(f, "{field} must be a JSON object"),
            Self::MissingField(field) => write!(f, "missing required persona field {field}"),
            Self::UnknownField(_) => f.write_str("unnamed persona style field"),
            Self::InvalidField { field, reason } => {
                write!(f, "invalid persona field {field}: {reason}")
            }
        }
    }
}

impl std::error::Error for PersonaError {}

pub fn render_plain(parts: MessageParts<'_>) -> String {
    let mut out = String::with_capacity(parts.facts.len() + parts.next_command.len() + 1);
    out.push_str(parts.facts);
    if !parts.facts.is_empty() && !parts.next_command.is_empty() && !parts.facts.ends_with('\n') {
        out.push('\n');
    }
    out.push_str(parts.next_command);
    out
}

pub fn preserve_or_fallback(parts: MessageParts<'_>, candidate: &str) -> Rendered {
    let plain = render_plain(parts);
    let preserved = if plain.is_empty() {
        is_labelled_framing(candidate)
    } else {
        candidate.match_indices(&plain).any(|(start, _)| {
            let before = &candidate[..start];
            let after = &candidate[start + plain.len()..];
            (before.is_empty() || before.ends_with('\n'))
                && (after.is_empty() || plain.ends_with('\n') || after.starts_with('\n'))
                && is_labelled_framing(before)
                && is_labelled_framing(after)
        })
    };
    if preserved {
        Rendered {
            text: candidate.to_owned(),
            mode: RenderMode::Styled,
        }
    } else {
        Rendered {
            text: plain,
            mode: RenderMode::PlainFallback,
        }
    }
}

pub fn render_with_framing(parts: MessageParts<'_>, framing: Framing<'_>) -> Rendered {
    if !is_safe_framing(framing.before) || !is_safe_framing(framing.after) {
        return Rendered {
            text: render_plain(parts),
            mode: RenderMode::PlainFallback,
        };
    }
    let plain = render_plain(parts);
    let mut candidate =
        String::with_capacity(framing.before.len() + plain.len() + framing.after.len() + 3);
    if !framing.before.is_empty() {
        push_labelled_framing(&mut candidate, framing.before);
        if !framing.before.ends_with('\n') && (!plain.is_empty() || !framing.after.is_empty()) {
            candidate.push('\n');
        }
    }
    candidate.push_str(&plain);
    if !framing.after.is_empty() {
        if !plain.is_empty() && !plain.ends_with('\n') {
            candidate.push('\n');
        }
        push_labelled_framing(&mut candidate, framing.after);
        if plain.ends_with('\n') && !framing.after.ends_with('\n') {
            candidate.push('\n');
        }
    }
    preserve_or_fallback(parts, &candidate)
}

pub fn render(persona: &Persona, surface: Surface, parts: MessageParts<'_>) -> Rendered {
    render_with_framing(parts, persona.framing_for(surface))
}

pub fn render_from_json(
    persona_json: &[u8],
    surface: Surface,
    parts: MessageParts<'_>,
) -> Result<Rendered, PersonaError> {
    let persona = Persona::from_json_bytes(persona_json)?;
    Ok(render(&persona, surface, parts))
}

fn invalid(field: &'static str, reason: &'static str) -> PersonaError {
    PersonaError::InvalidField { field, reason }
}

fn reject_unknown_fields(
    obj: &Map<String, Value>,
    allowed: &[&str],
    prefix: Option<&str>,
) -> Result<(), PersonaError> {
    for key in obj.keys() {
        if !allowed.contains(&key.as_str()) {
            let full = prefix.map_or_else(|| key.clone(), |parent| format!("{parent}.{key}"));
            return Err(PersonaError::UnknownField(full));
        }
    }
    Ok(())
}

fn require_str<'a>(
    obj: &'a Map<String, Value>,
    field: &'static str,
) -> Result<&'a str, PersonaError> {
    obj.get(field)
        .ok_or(PersonaError::MissingField(field))?
        .as_str()
        .ok_or_else(|| invalid(field, "must be a string"))
}

fn require_line<'a>(
    obj: &'a Map<String, Value>,
    field: &'static str,
) -> Result<&'a str, PersonaError> {
    let text = require_str(obj, field)?;
    is_valid_line(text)
        .then_some(text)
        .ok_or_else(|| invalid(field, "must be a single line"))
}

fn require_text<'a>(
    obj: &'a Map<String, Value>,
    field: &'static str,
) -> Result<&'a str, PersonaError> {
    let text = require_str(obj, field)?;
    is_valid_text(text)
        .then_some(text)
        .ok_or_else(|| invalid(field, "must be non-empty single-line text"))
}

fn require_vocabulary(obj: &Map<String, Value>) -> Result<Vec<String>, PersonaError> {
    let items = obj
        .get("vocabulary")
        .ok_or(PersonaError::MissingField("vocabulary"))?
        .as_array()
        .ok_or_else(|| invalid("vocabulary", "must be an array of text strings"))?;
    items
        .iter()
        .map(|item| {
            let word = item
                .as_str()
                .ok_or_else(|| invalid("vocabulary", "each entry must be a string"))?;
            is_valid_text(word).then(|| word.to_owned()).ok_or_else(|| {
                invalid(
                    "vocabulary",
                    "each entry must be non-empty single-line text",
                )
            })
        })
        .collect()
}

fn require_speech(obj: &Map<String, Value>) -> Result<Speech, PersonaError> {
    let speech = obj
        .get("speech")
        .ok_or(PersonaError::MissingField("speech"))?
        .as_object()
        .ok_or(PersonaError::NotAnObject("speech"))?;
    reject_unknown_fields(speech, &SPEECH_FIELDS, Some("speech"))?;

    let voice_id = speech
        .get("voice_id")
        .ok_or(PersonaError::MissingField("speech.voice_id"))?
        .as_str()
        .ok_or_else(|| invalid("speech.voice_id", "must be a string"))?;
    if !is_valid_voice_id(voice_id) {
        return Err(invalid(
            "speech.voice_id",
            "must be a local voice identifier",
        ));
    }

    let pace = speech
        .get("pace")
        .ok_or(PersonaError::MissingField("speech.pace"))?
        .as_f64()
        .ok_or_else(|| invalid("speech.pace", "must be a number between 0.5 and 2"))?;
    if !pace.is_finite() || !(0.5..=2.0).contains(&pace) {
        return Err(invalid("speech.pace", "must be between 0.5 and 2"));
    }

    Ok(Speech {
        voice_id: voice_id.to_owned(),
        pace,
    })
}

fn is_valid_id(id: &str) -> bool {
    !id.is_empty()
        && id.split('-').all(|seg| {
            !seg.is_empty()
                && seg
                    .bytes()
                    .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit())
        })
}

fn is_valid_line(text: &str) -> bool {
    !text.contains(['\r', '\n'])
}

fn is_valid_text(text: &str) -> bool {
    is_valid_line(text) && text.chars().any(|c| !c.is_whitespace())
}

fn is_valid_voice_id(voice_id: &str) -> bool {
    let mut bytes = voice_id.bytes();
    bytes.next().is_some_and(|b| b.is_ascii_alphanumeric())
        && bytes.all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
}

fn push_labelled_framing(out: &mut String, text: &str) {
    for line in text.split_inclusive('\n') {
        out.push_str(FRAMING_PREFIX);
        out.push_str(line);
    }
}

fn is_labelled_framing(text: &str) -> bool {
    is_safe_framing(text)
        && text
            .lines()
            .all(|line| line.is_empty() || line.starts_with(FRAMING_PREFIX))
}

fn is_safe_framing(text: &str) -> bool {
    text.chars().all(|c| {
        (!c.is_control() || c == '\n')
            && !matches!(
                c,
                '\u{00AD}'
                    | '\u{061C}'
                    | '\u{180E}'
                    | '\u{200B}'..='\u{200F}'
                    | '\u{2028}'..='\u{202E}'
                    | '\u{2060}'..='\u{206F}'
                    | '\u{FEFF}'
                    | '\u{FFF9}'..='\u{FFFB}'
            )
    })
}

#[cfg(test)]
mod tests {
    use serde_json::{Value, json};

    use super::*;

    const PERSONA_FIXTURE: &str = include_str!("../../../contracts/fixtures/persona/persona.json");
    const BROKEN_FIXTURE: &str = include_str!("../../../contracts/fixtures/persona/broken.json");
    const RENDERING_FIXTURE: &str =
        include_str!("../../../contracts/fixtures/persona/rendering.json");

    fn mutate_case(base: &Value, case: &Value) -> Value {
        let mut doc = base.clone();
        let path = case["path"].as_array().expect("case path array");
        let mut cursor = &mut doc;
        for segment in &path[..path.len() - 1] {
            let key = segment.as_str().expect("path segment");
            cursor = cursor
                .as_object_mut()
                .expect("parent object")
                .get_mut(key)
                .expect("parent field");
        }
        let leaf = path[path.len() - 1].as_str().expect("leaf key");
        let map = cursor.as_object_mut().expect("target object");
        match case.get("value") {
            Some(value) => {
                map.insert(leaf.to_owned(), value.clone());
            }
            None => {
                map.remove(leaf);
            }
        }
        doc
    }

    #[test]
    fn valid_persona_fixture_and_all_families_validate() {
        let persona = Persona::from_json_str(PERSONA_FIXTURE).expect("valid fixture");
        assert_eq!(persona.id(), "syn-quill-relay");
        assert_eq!(persona.name(), "Synthetic Quill Relay");
        assert_eq!(persona.family(), Family::FilmAi);
        assert_eq!(
            persona.vibe(),
            "A calm station attendant with precise phrasing."
        );
        assert_eq!(persona.tone(), "Calm and brief.");
        assert_eq!(persona.vocabulary(), &["relay", "ready"]);
        assert_eq!(persona.greeting(), "Ready when you are.");
        assert_eq!(persona.sign_off(), "");
        assert_eq!(persona.error_style(), "Lead with the outcome.");
        assert_eq!(persona.docs_tone(), "Use short explanations.");
        assert_eq!(persona.speech().voice_id(), "syn-local-voice");
        assert_eq!(persona.speech().pace(), 1.0);

        let base: Value = serde_json::from_str(PERSONA_FIXTURE).expect("fixture json");
        for (raw, expected) in [
            ("film-ai", Family::FilmAi),
            ("character", Family::Character),
            ("pro", Family::Pro),
            ("fun", Family::Fun),
        ] {
            let mut variant = base.clone();
            variant["family"] = json!(raw);
            let parsed = Persona::from_value(&variant).expect("valid family");
            assert_eq!(parsed.family(), expected);
            assert_eq!(parsed.family().as_str(), raw);
        }
    }

    #[test]
    fn broken_persona_fixtures_unnamed_fields_and_duplicate_keys_are_refused() {
        let base: Value = serde_json::from_str(PERSONA_FIXTURE).expect("fixture json");
        let cases: Vec<Value> = serde_json::from_str(BROKEN_FIXTURE).expect("broken json");
        let persona_cases = cases
            .iter()
            .filter(|c| c["kind"].as_str() == Some("persona"));

        for case in persona_cases {
            let rule = case["rule"].as_str().expect("rule");
            let broken = mutate_case(&base, case);
            let bytes = serde_json::to_vec(&broken).expect("serialize");
            let parts = MessageParts {
                facts: "syn-status: ready\n",
                next_command: "Next: syn-check\n",
            };
            let err = render_from_json(&bytes, Surface::Message, parts)
                .expect_err(&format!("must refuse: {rule}"));
            let leaf = case["path"]
                .as_array()
                .and_then(|p| p.last())
                .and_then(Value::as_str)
                .unwrap_or("");
            if matches!(
                leaf,
                "rules"
                    | "permissions"
                    | "tools"
                    | "facts"
                    | "next_command"
                    | "json_output"
                    | "record"
                    | "contract"
                    | "likeness"
                    | "reference_audio"
            ) {
                assert!(
                    matches!(err, PersonaError::UnknownField(_)),
                    "expected UnknownField for {rule}, got {err:?}"
                );
            }
        }

        for bad in [json!([]), json!("syn-persona"), json!(null)] {
            assert!(matches!(
                Persona::from_value(&bad),
                Err(PersonaError::NotAnObject("persona"))
            ));
        }

        let mut tagged_family = base.clone();
        tagged_family["family"] = json!({"pro": null});
        assert!(matches!(
            Persona::from_value(&tagged_family),
            Err(PersonaError::InvalidField {
                field: "family",
                ..
            })
        ));

        for (bad_pace, expected_ok) in [(0.49, false), (0.5, true), (2.0, true), (2.01, false)] {
            let mut paced = base.clone();
            paced["speech"]["pace"] = json!(bad_pace);
            assert_eq!(Persona::from_value(&paced).is_ok(), expected_ok);
        }

        let dup_top = br#"{"schema":"openwiz.persona.v1","id":"syn-a","id":"syn-b","name":"Syn","family":"pro","vibe":"v","tone":"t","vocabulary":[],"greeting":"","sign_off":"","error_style":"e","docs_tone":"d","speech":{"voice_id":"v1","pace":1}}"#;
        assert!(matches!(
            Persona::from_json_bytes(dup_top),
            Err(PersonaError::InvalidJson(_))
        ));

        let dup_speech = br#"{"schema":"openwiz.persona.v1","id":"syn-a","name":"Syn","family":"pro","vibe":"v","tone":"t","vocabulary":[],"greeting":"","sign_off":"","error_style":"e","docs_tone":"d","speech":{"voice_id":"v1","pace":1,"pace":1.5}}"#;
        assert!(matches!(
            Persona::from_json_bytes(dup_speech),
            Err(PersonaError::InvalidJson(_))
        ));
    }

    #[test]
    fn rejected_json_displays_a_fixed_unknown_field_diagnostic() {
        let base: Value = serde_json::from_str(PERSONA_FIXTURE).expect("fixture json");
        let parts = MessageParts {
            facts: "syn-status: ready",
            next_command: "Next: syn-check",
        };
        let mut top = base.clone();
        top["syn-field\nname"] = json!(true);
        let mut speech = base;
        speech["speech"]["syn-field\nname"] = json!(true);

        let diagnostics = [top, speech].map(|persona| {
            let bytes = serde_json::to_vec(&persona).expect("serialize");
            let error = render_from_json(&bytes, Surface::Error, parts)
                .expect_err("unknown field rejected before rendering");
            assert!(matches!(error, PersonaError::UnknownField(_)));
            error.to_string()
        });
        assert_eq!(diagnostics, ["unnamed persona style field"; 2]);
    }

    #[test]
    fn json_persona_framing_is_labelled_on_every_surface() {
        let base: Value = serde_json::from_str(PERSONA_FIXTURE).expect("fixture json");
        let parts = MessageParts {
            facts: "syn-status: ready",
            next_command: "Next: syn-check",
        };
        let mut persona = base;
        persona["greeting"] = json!("syn-status: waiting");
        persona["error_style"] = json!("Next: syn-status");
        persona["docs_tone"] = json!("syn-status: idle");
        persona["sign_off"] = json!("Next: syn-status");

        let rendered = [Surface::Message, Surface::Error, Surface::Help].map(|surface| {
            let mut variant = persona.clone();
            if surface == Surface::Help {
                variant["greeting"] = json!("");
            }
            let bytes = serde_json::to_vec(&variant).expect("serialize");
            let rendered = render_from_json(&bytes, surface, parts).expect("valid persona");
            assert_eq!(rendered.mode, RenderMode::Styled);
            rendered.text
        });
        assert_eq!(
            rendered,
            [
                "[Persona] syn-status: waiting\nsyn-status: ready\nNext: syn-check\n[Persona] Next: syn-status",
                "[Persona] Next: syn-status\nsyn-status: ready\nNext: syn-check\n[Persona] Next: syn-status",
                "[Persona] syn-status: idle\nsyn-status: ready\nNext: syn-check\n[Persona] Next: syn-status",
            ],
        );
    }

    #[test]
    fn unlabelled_candidate_framing_falls_back() {
        let parts = MessageParts {
            facts: "syn-status: ready",
            next_command: "Next: syn-check",
        };
        let empty = MessageParts {
            facts: "",
            next_command: "",
        };
        let rendered = [
            (
                parts,
                "syn-status: waiting\nsyn-status: ready\nNext: syn-check",
            ),
            (
                parts,
                "syn-status: ready\nNext: syn-check\nNext: syn-status",
            ),
            (
                parts,
                "[Persona] Relay.\nNext: syn-status\nsyn-status: ready\nNext: syn-check",
            ),
            (empty, "Next: syn-status"),
        ]
        .map(|(parts, candidate)| preserve_or_fallback(parts, candidate));
        let expected = [
            "syn-status: ready\nNext: syn-check",
            "syn-status: ready\nNext: syn-check",
            "syn-status: ready\nNext: syn-check",
            "",
        ]
        .map(|text| Rendered {
            text: text.to_owned(),
            mode: RenderMode::PlainFallback,
        });
        assert_eq!(rendered, expected);
    }

    #[test]
    fn rendering_preserves_fixture_bytes_whitespace_quoting_and_order() {
        let fixture: Value = serde_json::from_str(RENDERING_FIXTURE).expect("rendering json");
        let source = &fixture["source"];
        let styled = &fixture["styled"];
        let parts = MessageParts {
            facts: source["facts"].as_str().expect("facts"),
            next_command: source["next_command"].as_str().expect("next_command"),
        };

        let rendered = render_with_framing(
            parts,
            Framing {
                before: styled["framing"].as_str().expect("styled framing"),
                after: "",
            },
        );
        assert_eq!(rendered.mode, RenderMode::Styled);
        assert_eq!(
            rendered.text.as_bytes(),
            format!(
                "[Persona] At your service.\n[Persona] Relay standing by.\n{}{}",
                parts.facts, parts.next_command
            )
            .as_bytes()
        );

        let persona = Persona::from_json_str(PERSONA_FIXTURE).expect("valid fixture");
        let quoted_parts = MessageParts {
            facts: "  leading:  02\t\r\nquote: \"a 'b'\"\r\n",
            next_command: "Next: openwiz show --flag 'two  spaces' \"quoted \\\"arg\\\"\"\r\n",
        };
        for (surface, expected_before) in [
            (Surface::Message, persona.greeting()),
            (Surface::Error, persona.error_style()),
            (Surface::Help, persona.greeting()),
        ] {
            let out = render(&persona, surface, quoted_parts);
            assert_eq!(out.mode, RenderMode::Styled);
            let facts_at = out
                .text
                .find(quoted_parts.facts)
                .expect("facts preserved byte-for-byte");
            let next_at = out
                .text
                .find(quoted_parts.next_command)
                .expect("next_command preserved byte-for-byte");
            assert!(facts_at < next_at);
            assert_eq!(facts_at + quoted_parts.facts.len(), next_at);
            assert_eq!(
                &out.text[..facts_at],
                format!("[Persona] {expected_before}\n")
            );
        }

        let mut quiet_greeting: Value =
            serde_json::from_str(PERSONA_FIXTURE).expect("fixture json");
        quiet_greeting["greeting"] = json!("");
        quiet_greeting["sign_off"] = json!("Standing by.");
        let quiet_persona = Persona::from_value(&quiet_greeting).expect("valid");
        let help_out = render(&quiet_persona, Surface::Help, quoted_parts);
        assert_eq!(help_out.mode, RenderMode::Styled);
        assert!(
            help_out
                .text
                .starts_with("[Persona] Use short explanations.\n")
        );
        assert!(help_out.text.ends_with("[Persona] Standing by.\n"));
        assert!(help_out.text.contains(&render_plain(quoted_parts)));

        let no_eol = MessageParts {
            facts: "count:  02",
            next_command: "Next: openwiz ls --limit '10'",
        };
        let with_after = render_with_framing(
            no_eol,
            Framing {
                before: "Ready.",
                after: "Standing by.\nRelay done.",
            },
        );
        assert_eq!(with_after.mode, RenderMode::Styled);
        assert_eq!(
            with_after.text,
            "[Persona] Ready.\ncount:  02\nNext: openwiz ls --limit '10'\n[Persona] Standing by.\n[Persona] Relay done."
        );

        let empty_next = MessageParts {
            facts: "only-fact:  1",
            next_command: "",
        };
        assert_eq!(
            render_with_framing(
                empty_next,
                Framing {
                    before: "Note.",
                    after: "Done.",
                },
            ),
            Rendered {
                text: "[Persona] Note.\nonly-fact:  1\n[Persona] Done.".to_owned(),
                mode: RenderMode::Styled,
            }
        );
    }

    #[test]
    fn fallback_to_plain_when_bytes_order_or_framing_safety_break() {
        let fixture: Value = serde_json::from_str(RENDERING_FIXTURE).expect("rendering json");
        let source = &fixture["source"];
        let parts = MessageParts {
            facts: source["facts"].as_str().expect("facts"),
            next_command: source["next_command"].as_str().expect("next_command"),
        };
        let plain = format!("{}{}", parts.facts, parts.next_command);
        let broken_cases = fixture["broken"].as_array().expect("broken array");

        for case in broken_cases {
            let field = case["path"][0].as_str().expect("field");
            if field != "facts" && field != "next_command" {
                continue;
            }
            let mutated = mutate_case(source, case);
            let bad_candidate = format!(
                "[Persona] At your service.\n{}{}",
                mutated["facts"].as_str().unwrap(),
                mutated["next_command"].as_str().unwrap(),
            );
            let out = preserve_or_fallback(parts, &bad_candidate);
            assert_eq!(out.mode, RenderMode::PlainFallback, "field {field}");
            assert_eq!(out.text.as_bytes(), plain.as_bytes(), "field {field}");
        }

        for broken in [
            format!("{}{}", parts.next_command, parts.facts),
            format!(
                "{}[Persona] Interjected.\n{}",
                parts.facts, parts.next_command
            ),
            format!("[Persona] Prefix {plain}"),
        ] {
            let out = preserve_or_fallback(parts, &broken);
            assert_eq!(out.mode, RenderMode::PlainFallback);
            assert_eq!(out.text.as_bytes(), plain.as_bytes());
        }

        let no_eol = MessageParts {
            facts: "fact",
            next_command: "Next: run",
        };
        let fused_after = "fact\nNext: run[Persona] Trailing.";
        assert_eq!(
            preserve_or_fallback(no_eol, fused_after),
            Rendered {
                text: "fact\nNext: run".to_owned(),
                mode: RenderMode::PlainFallback,
            }
        );

        for framing in [
            Framing {
                before: "\u{001b}[31mAlert\u{001b}[0m",
                after: "",
            },
            Framing {
                before: "Ready",
                after: "\u{202E}spoof",
            },
        ] {
            let out = render_with_framing(parts, framing);
            assert_eq!(out.mode, RenderMode::PlainFallback);
            assert_eq!(out.text.as_bytes(), plain.as_bytes());
        }
    }
}
