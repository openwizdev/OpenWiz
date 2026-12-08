use super::report::{Margin, Margins, Tokens, TokensUnknown};

pub const METHOD: &str = "utf8-bytes-div-4-ceil";

pub fn tokens(_text: &[u8]) -> Tokens {
    Tokens::Unknown {
        reason: TokensUnknown::NotRead,
    }
}

pub fn margins() -> Margins {
    Margins {
        claude: Margin::Unmeasured,
        gpt: Margin::Unmeasured,
    }
}
