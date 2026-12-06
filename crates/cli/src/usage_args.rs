use crate::UsageError;

#[derive(Debug, Default, PartialEq, Eq)]
pub struct UsageArgs {
    pub json: bool,
    pub record: bool,
}

pub fn parse(args: &[String]) -> Result<UsageArgs, UsageError> {
    let mut options = UsageArgs::default();
    for arg in args {
        match arg.as_str() {
            "--json" if !options.json => options.json = true,
            "--record" if !options.record => options.record = true,
            _ => return Err(UsageError("expected [--json] [--record]".to_owned())),
        }
    }
    Ok(options)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selects_only_the_requested_flags() {
        let cases: &[(&[&str], bool, bool)] = &[
            (&[], false, false),
            (&["--json"], true, false),
            (&["--record"], false, true),
            (&["--json", "--record"], true, true),
            (&["--record", "--json"], true, true),
        ];

        for &(flags, json, record) in cases {
            let args: Vec<_> = flags.iter().map(|flag| (*flag).to_owned()).collect();
            assert_eq!(parse(&args), Ok(UsageArgs { json, record }), "{flags:?}");
        }
    }

    #[test]
    fn rejects_arguments_outside_the_usage_forms() {
        let cases: &[&[&str]] = &[
            &["--unknown"],
            &["lane"],
            &["--json", "lane"],
            &["--record=true"],
            &["--"],
            &["--json", "--json"],
            &["--record", "--record"],
        ];

        for &flags in cases {
            let args: Vec<_> = flags.iter().map(|flag| (*flag).to_owned()).collect();
            assert_eq!(
                parse(&args),
                Err(UsageError("expected [--json] [--record]".to_owned())),
                "{flags:?}",
            );
        }
    }
}
