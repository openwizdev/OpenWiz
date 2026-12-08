use super::Context;
use super::report::{AgentEntry, AgentName, AgentState, AgentUnknown};

pub fn agents(_context: &Context) -> Vec<AgentEntry> {
    AgentName::ALL
        .into_iter()
        .map(|agent| AgentEntry {
            agent,
            state: AgentState::Unknown {
                reason: AgentUnknown::NotRead,
            },
        })
        .collect()
}
