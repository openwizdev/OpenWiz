use std::ffi::OsString;
use std::io::Write;

pub fn run(_args: &[OsString], _stdout: &mut dyn Write, stderr: &mut dyn Write) -> i32 {
    let _ = writeln!(stderr, "openwiz status: not built yet");
    crate::EXIT_USAGE
}
