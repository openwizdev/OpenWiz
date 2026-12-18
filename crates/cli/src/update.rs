use std::ffi::OsString;
use std::io::Write;

pub const COMMAND: &str = "update";

pub fn run(_args: &[OsString], _stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    let _ = writeln!(stderr, "openwiz update: not built yet");
    crate::EXIT_USAGE
}
