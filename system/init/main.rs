use std::{process, thread, time::Duration};

fn main() {
    if process::id() != 1 {
        process::exit(1);
    }

    println!("ASTITVA_INIT");
    thread::sleep(Duration::from_secs(5));
    println!("ASTITVA_ALIVE");

    // Returning from PID 1 would panic the kernel.
    loop {
        thread::sleep(Duration::from_secs(60));
    }
}
