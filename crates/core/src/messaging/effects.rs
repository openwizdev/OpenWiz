use serde::{Deserialize, Serialize};

use crate::model::{Fact, SessionId};
use crate::source::Placement;

use super::send::SendGap;

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Activity {
    Idle,
    Running,
    Errored,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum QueuedWork {
    None,
    Waiting,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TargetRecord {
    pub id: SessionId,
    pub title: Fact<String>,
    pub activity: Fact<Activity>,
    pub hidden: Fact<bool>,
    pub archived: Fact<bool>,
    pub placement: Fact<Placement>,
    pub host_connected: Option<Fact<bool>>,
    pub queued_work: Fact<QueuedWork>,
    pub queued_message_count: Fact<u64>,
    pub pending_interaction: Fact<bool>,
    pub problems: Vec<SendGap>,
}
