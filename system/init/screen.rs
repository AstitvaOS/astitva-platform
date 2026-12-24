//! Draw the brand boot screen on the Linux framebuffer.
use std::{fs::OpenOptions, io, os::fd::AsRawFd, os::unix::fs::FileExt};

/// Pixels and position in the 1920x1080 brand layout.
struct Layer {
    data: &'static [u8],
    w: usize,
    h: usize,
    channels: usize,
    x: f32,
    y: f32,
}

macro_rules! layer {
    ($name:literal, $w:literal, $h:literal, $channels:literal, $x:literal, $y:literal) => {
        Layer {
            data: include_bytes!(concat!(env!("ASSETS"), "/", $name)),
            w: $w,
            h: $h,
            channels: $channels,
            x: $x,
            y: $y,
        }
    };
}

// The brand rules hide the progress bar until there is a real estimate to show.
static LAYERS: [Layer; 4] = [
    layer!("background", 1920, 1080, 3, 0.0, 0.0),
    layer!("logo", 389, 343, 4, 766.0, 269.0),
    layer!("tagline", 533, 43, 4, 694.0, 981.0),
    layer!("starting", 715, 45, 4, 603.0, 743.0),
];

unsafe extern "C" {
    fn ioctl(fd: i32, request: i32, ...) -> i32;
}

impl Layer {
    /// Blend the part of this layer that crosses screen row `y`.
    fn blend(&self, row: &mut [[f32; 3]], y: usize, height: usize) {
        let (sx, sy) = (row.len() as f32 / 1920.0, height as f32 / 1080.0);
        // The wallpaper covers the screen; everything else fits inside it.
        let s = if self.channels == 3 { sx.max(sy) } else { sx.min(sy) };
        let left = (row.len() as f32 - 1920.0 * s) / 2.0 + self.x * s;
        let top = (height as f32 - 1080.0 * s) / 2.0 + self.y * s;
        let v = (y as f32 + 0.5 - top) / s - 0.5;
        if v < -0.5 || v > self.h as f32 - 0.5 {
            return;
        }
        let end = ((left + self.w as f32 * s).ceil() as usize).min(row.len());
        for (x, px) in row[..end].iter_mut().enumerate().skip(left.max(0.0) as usize) {
            let u = (x as f32 + 0.5 - left) / s - 0.5;
            let (fu, fv) = (u - u.floor(), v - v.floor());
            let mut p = [0f32; 4];
            for (dx, dy, k) in [
                (0, 0, (1.0 - fu) * (1.0 - fv)),
                (1, 0, fu * (1.0 - fv)),
                (0, 1, (1.0 - fu) * fv),
                (1, 1, fu * fv),
            ] {
                let q = self.at(u.floor() as isize + dx, v.floor() as isize + dy);
                for c in 0..4 {
                    p[c] += q[c] * k;
                }
            }
            for c in 0..3 {
                px[c] = p[c] + px[c] * (1.0 - p[3]);
            }
        }
    }

    fn at(&self, x: isize, y: isize) -> [f32; 4] {
        let x = x.clamp(0, self.w as isize - 1) as usize;
        let y = y.clamp(0, self.h as isize - 1) as usize;
        let p = &self.data[(y * self.w + x) * self.channels..][..self.channels];
        let a = if self.channels == 4 { p[3] as f32 / 255.0 } else { 1.0 };
        [p[0] as f32 * a, p[1] as f32 * a, p[2] as f32 * a, a]
    }
}

pub fn show() -> io::Result<()> {
    let fb = OpenOptions::new().read(true).write(true).open("/dev/fb0")?;
    // struct fb_var_screeninfo (160 bytes) and fb_fix_screeninfo (80 bytes) on 64-bit Linux.
    let (mut var, mut fix) = ([0u32; 40], [0u64; 10]);
    // SAFETY: each buffer has the size and alignment the kernel writes for its request.
    if unsafe { ioctl(fb.as_raw_fd(), 0x4600, var.as_mut_ptr()) } != 0
        || unsafe { ioctl(fb.as_raw_fd(), 0x4602, fix.as_mut_ptr()) } != 0
    {
        return Err(io::Error::last_os_error());
    }
    let (w, h, stride) = (var[0] as usize, var[1] as usize, fix[6] as u32 as usize);
    let shift = [var[8], var[11], var[14]];
    if var[6] != 32 || w == 0 || h == 0 || stride < w * 4 || shift.iter().any(|s| *s > 24) {
        return Err(io::ErrorKind::Unsupported.into());
    }
    let mut out = vec![0u8; h * stride];
    let mut row = vec![[0f32; 3]; w];
    for (y, line) in out.chunks_exact_mut(stride).enumerate() {
        for layer in &LAYERS {
            layer.blend(&mut row, y, h);
        }
        for (bytes, px) in line.chunks_exact_mut(4).zip(&row) {
            let v = (0..3).fold(0, |v, c| v | ((px[c] + 0.5) as u8 as u32) << shift[c]);
            bytes.copy_from_slice(&v.to_le_bytes());
        }
    }
    // One write: Linux 6.18 drops the screen update for a write of exactly one row.
    fb.write_all_at(&out, 0)
}
