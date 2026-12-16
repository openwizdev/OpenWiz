use std::time::Instant;

use serde::{Deserialize, Serialize};

use crate::model::SessionId;
use crate::prompt::ReadyPrompt;
use crate::source::SourceError;

use super::effects::TargetRecord;
use super::{InvalidRequest, Mode};

pub trait Messenger: Send + Sync {
    fn name(&self) -> &str;

    fn tested_version(&self) -> &str;

    fn check_target_id(&self, id: &SessionId) -> Result<(), InvalidRequest>;

    fn version(&self, deadline: Instant) -> Result<String, SourceError>;

    fn read_target(&self, id: &SessionId, deadline: Instant) -> Result<TargetRecord, SourceError>;

    fn tell(&self, id: &SessionId, mode: Mode, text: &str, deadline: Instant) -> TellReply;

    fn tell_prompt(
        &self,
        id: &SessionId,
        mode: Mode,
        prompt: &ReadyPrompt,
        deadline: Instant,
    ) -> TellReply {
        if prompt.attachments.is_empty() {
            self.tell(id, mode, &prompt.text, deadline)
        } else {
            TellReply::NotStarted
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WaitingOn {
    NotReported,
    Time,
    ThreadBusy,
    TurnStarting,
    Provisioning,
    HostOffline,
    Interaction,
    Plugin,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Rejection {
    NotFound,
    InvalidInput,
    UnsupportedMode,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum TellReply {
    Sent,
    Queued {
        waiting_on: WaitingOn,
        queued_message_id: String,
    },
    Rejected(Rejection),
    NotStarted,
    Unclear {
        reason: UncertainReason,
        gaps: Vec<SendGap>,
    },
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum UncertainReason {
    TimedOut,
    EndedWithoutExitCode,
    NotJson,
    UnexpectedReceipt,
    UndocumentedError,
    CallNotConfirmed,
    InterruptedAfterDispatchMark,
}

impl UncertainReason {
    pub fn words(self) -> &'static str {
        match self {
            Self::TimedOut => "the provider did not answer in time",
            Self::EndedWithoutExitCode => "the provider's command ended without an exit code",
            Self::NotJson => "the provider's reply was not JSON",
            Self::UnexpectedReceipt => "the receipt was not the documented shape",
            Self::UndocumentedError => {
                "the provider failed with an error that is not a documented rejection"
            }
            Self::CallNotConfirmed => "the call could not be confirmed to have run cleanly",
            Self::InterruptedAfterDispatchMark => {
                "interrupted: the sender stopped after the dispatching mark and before \
                 recording an outcome"
            }
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
pub struct SendGap {
    pub subject: String,
    pub detail: String,
}

pub(crate) fn read_failure(read: &str, error: &SourceError) -> String {
    match error {
        SourceError::NotFound { .. } => format!("{read} reported it not found"),
        SourceError::InvalidId { .. } => format!("{read} was not run: the id is not safe to pass"),
        SourceError::CommandFailed {
            exit_code: Some(code),
            ..
        } => format!("{read} exited {code}"),
        SourceError::CommandFailed {
            exit_code: None, ..
        } => format!("{read} ended without an exit code"),
        SourceError::TimedOut { after_ms } => format!("{read} timed out after {after_ms} ms"),
        SourceError::Malformed { .. } => {
            format!("{read} returned output that is not the documented shape")
        }
        SourceError::Unavailable { .. } => format!("{read} could not be run"),
    }
}
