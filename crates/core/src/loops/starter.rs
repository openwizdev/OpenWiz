use std::fmt;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Starter<'a> {
    T3,
    Harness(&'a str),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum StarterError {
    Missing,
    Invalid,
}

impl fmt::Display for StarterError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::Missing => "starter is required",
            Self::Invalid => "starter must be t3 or harness:<name>",
        })
    }
}

impl std::error::Error for StarterError {}

impl<'a> Starter<'a> {
    pub fn parse(value: Option<&'a str>) -> Result<Self, StarterError> {
        let value = value.ok_or(StarterError::Missing)?;
        if value == "t3" {
            return Ok(Self::T3);
        }
        value
            .strip_prefix("harness:")
            .filter(|name| !name.is_empty() && !name.chars().any(char::is_control))
            .map(Self::Harness)
            .ok_or(StarterError::Invalid)
    }
}

#[cfg(test)]
mod tests {
    use super::{Starter, StarterError};

    #[test]
    fn explicit_starters_preserve_the_exact_harness_name() {
        let cases = [
            ("t3", Starter::T3),
            (
                "harness:synthetic-harness",
                Starter::Harness("synthetic-harness"),
            ),
            (
                "harness: Synthetic:Harness é ",
                Starter::Harness(" Synthetic:Harness é "),
            ),
        ];

        for (value, expected) in cases {
            assert_eq!(Starter::parse(Some(value)), Ok(expected));
        }
    }

    #[test]
    fn missing_and_malformed_starters_are_refused() {
        let cases = [
            (None, StarterError::Missing),
            (Some(""), StarterError::Invalid),
            (Some("T3"), StarterError::Invalid),
            (Some(" t3 "), StarterError::Invalid),
            (Some("t3:synthetic"), StarterError::Invalid),
            (Some("harness"), StarterError::Invalid),
            (Some("harness:"), StarterError::Invalid),
            (Some("harness:synthetic\nname"), StarterError::Invalid),
            (Some("harness:synthetic\0name"), StarterError::Invalid),
            (Some("harness:synthetic\u{0085}name"), StarterError::Invalid),
        ];

        for (value, expected) in cases {
            assert_eq!(Starter::parse(value), Err(expected), "{value:?}");
        }
    }

    #[test]
    fn refusals_use_fixed_diagnostics() {
        let cases = [
            (None, "starter is required", "Missing"),
            (
                Some("synthetic-unrecognised"),
                "starter must be t3 or harness:<name>",
                "Invalid",
            ),
            (
                Some("harness:synthetic\nname"),
                "starter must be t3 or harness:<name>",
                "Invalid",
            ),
        ];

        for (value, display, debug) in cases {
            let error = Starter::parse(value).unwrap_err();
            assert_eq!(error.to_string(), display);
            assert_eq!(format!("{error:?}"), debug);
        }
    }
}
