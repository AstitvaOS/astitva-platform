use std::{
    fs,
    io::{self, Write},
    process, thread,
    time::Duration,
};

/// Print to the console, or to the kernel log if the console rejects writes.
/// A PC without a serial port does that, and println! would then panic PID 1.
fn say(line: &str) {
    if writeln!(io::stdout(), "{line}").is_err() {
        let _ = fs::write("/dev/kmsg", format!("{line}\n"));
    }
}

fn main() {
    if process::id() != 1 {
        process::exit(1);
    }

    say("ASTITVA_INIT");
    thread::sleep(Duration::from_secs(5));
    say("ASTITVA_ALIVE");

    // Returning from PID 1 would panic the kernel.
    loop {
        thread::sleep(Duration::from_secs(60));
    }
}
