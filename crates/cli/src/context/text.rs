use super::report::{AgentState, Answer, Margin, Outcome, Report, Tokens};

pub fn report(report: &Report) -> String {
    let margin = |m: &Margin| match m {
        Margin::Unmeasured => "unmeasured".to_owned(),
        Margin::Measured {
            low_percent,
            high_percent,
            ..
        } => format!("{low_percent:+}% to {high_percent:+}%"),
    };
    let mut out = format!(
        "openwiz context · project {} · read {} · skill use over {} days\n\
         Counts are estimates, about one token for every 4 bytes; margin: Claude {}, GPT {}.\n",
        report.project.folder,
        report.read_at,
        report.window.days,
        margin(&report.estimate.margins.claude),
        margin(&report.estimate.margins.gpt),
    );
    for entry in &report.agents {
        let name = entry.agent.display();
        match &entry.state {
            AgentState::Unknown { .. } => out.push_str(&format!(
                "{name}: unknown (this OpenWiz build does not read agent folders yet)\n"
            )),
            AgentState::NotInstalled => out.push_str(&format!("{name}: not installed\n")),
            AgentState::Installed { items, totals, .. } => {
                out.push_str(&format!(
                    "{name}: about {} tokens at launch, plus {} unknown\n",
                    totals.known_tokens, totals.unknown_items
                ));
                for item in items {
                    let tokens = match item.tokens {
                        Tokens::Estimate { value } => format!("about {value} tokens"),
                        Tokens::Unknown { .. } => "unknown".to_owned(),
                    };
                    out.push_str(&format!("  {} · {tokens}\n", crate::clean(&item.name)));
                }
            }
        }
    }
    if report.recommendations.is_empty() {
        out.push_str("No recommendations.\n");
    }
    for rec in &report.recommendations {
        out.push_str(&format!("{} · {}\n", rec.id, crate::clean(&rec.reason)));
    }
    out
}

pub fn answer(answer: &Answer) -> String {
    match &answer.outcome {
        Outcome::Refused { message, .. } => format!("{message}\n"),
        Outcome::Preview { changes, .. }
        | Outcome::Applied { changes, .. }
        | Outcome::Restored { changes, .. } => format!(
            "openwiz context {} {}: {} skill setting(s)\n",
            answer.kind.word(),
            answer.id,
            changes.len()
        ),
    }
}
