# x86-64 UEFI and Rust PID 1

The `missing` image deliberately omits `/init`. The `present` image adds only a minimal static Rust PID 1. The boot menu has two entries. **AstitvaOS** draws the brand boot screen and keeps kernel messages off the display; **AstitvaOS (show messages)** sends them to the screen and COM1 for troubleshooting. Init writes its markers to COM1. If COM1 is absent, writes to `/dev/console` fail and init uses the kernel log, which the second entry shows on screen. Neither unsigned test image is an installer or a usable operating system. Only run with an unprivileged account and disposable output directories, not physical disks. Use Ubuntu 24.04 amd64 with the packages and hashes in `inputs.lock`, plus the host C compiler. The inputs directory must be trusted and outside the checkout. Do not put archives, generated firmware variables or build outputs in Git.

## Permanent cache

Keep the layout specified by `inputs.lock` under `$INPUTS`. The Linux archive is the one verified for the kernel build. The four Ubuntu packages are cached from signed APT metadata and extracted locally without installing systemd. Keep the stock OVMF code and variable template read-only.

Changing versions requires a reviewed lock update. Runs still need the matching host build tools; this is not a self-contained compiler distribution.

## Offline build and manual replay

From the project root set `INPUTS` (exported absolute cache root), `KERNEL` (verified boot-profile artifacts) and `OUT` (empty private directory). Choose simple paths without spaces or commas. The initramfs is packed by `gen_init_cpio` from the pinned Linux source and holds only `/dev`, `/dev/console`, `/dev/kmsg`, `/dev/fb0` and, for `present`, `/init`. The `missing` archive must match the digest in `image.sh`. A missing console or any shell/init fallback invalidates the control.

```bash
export INPUTS
python3 -I system/tests/boot_test.py
bash system/image.sh "$INPUTS" "$KERNEL" "$OUT/negative" missing
python3 -I system/tests/boot.py "$OUT/negative" "$OUT/replay" missing
```

Within 90 seconds inspect `menu.ppm` in a second terminal. Only after seeing the highlighted **AstitvaOS** entry above **AstitvaOS (show messages)** in systemd-boot, confirm the reviewed frame. Save a copy before inspecting it; the runner refreshes the screenshot. From the replay directory:

```bash
cp menu.ppm inspected.ppm
# Inspect inspected.ppm, then acknowledge only if correct:
sha256sum inspected.ppm | cut -d' ' -f1 > confirm-menu
```

Only a matching frame triggers Return. QEMU uses TCG, fresh firmware variables, a snapshot disk and no network. Require Linux 6.18.71 startup, initramfs unpacking and `rdinit=/init` failing with `-2` (not found), followed by the missing-init or no-root panic and zero `ASTITVA_INIT` markers within 120 seconds. For `missing`, exit 0 is a successful negative control, not a working userspace. Exit 1 means failure and exit 2 means blocked or unverified. A blank screen at the end of either case is a failure; `screen.ppm` holds the last frame. Retain `result.json`, `argv.json`, the menu and final frames and serial logs for review.

## Positive control: Rust PID 1

For Rust 1.100.1, use the `rust.components` URLs and paths in `inputs.lock` under `$INPUTS`. During explicit acquisition verify `channel-rust-1.100.1.toml.asc` against the official Rust release key and match each archive to its `xz_hash` in the signed channel manifest. Keep rust-src for offline use. The build verifies the pinned archive digests, unpacks rustc and the host and musl standard libraries under the output directory, and uses the local compiler without a global install. No Cargo dependencies are needed.

Build a fresh negative control as above, then run:

```bash
bash system/image.sh "$INPUTS" "$KERNEL" "$OUT/positive" present
python3 -I system/tests/boot.py "$OUT/positive" "$OUT/run-positive" present "$OUT/negative"
python3 -I system/tests/boot.py "$OUT/positive" "$OUT/run-noserial" noserial "$OUT/negative"
python3 -I system/tests/boot.py "$OUT/positive" "$OUT/run-splash" splash "$OUT/negative"
python3 -I system/tests/boot.py "$OUT/negative" "$OUT/run-negative" missing
```

`noserial` boots the same positive image without COM1 and applies the same marker and liveness checks to the kernel log. The test adds a log on COM2 through an SMBIOS string; the image is unchanged. `splash` runs the same way on the boot screen entry and requires the logo in the final frame; the other cases use the messages entry.

The boot screen images in `init/assets` come from the AstitvaOS brand kit at 1920x1080 and are scaled to the display. There is no progress bar yet because init has no real progress to report.

Confirm the selected menu frame separately for each replay. Use fresh run directories. The positive case checks the paired manifests, kernel inputs, bootloader, stub, OS identity, command line, and parsed newc content and device metadata. Only the root-owned executable `/init` (0755) may differ. The positive test requires exactly one `ASTITVA_INIT` followed by one `ASTITVA_ALIVE`, no panic or reset, and a running VM ten seconds after the first marker. Marker times are host observations relative to menu selection, not kernel timestamps. The runner stops its test VM after measurement. All four cases must pass; neither marker commits a boot slot. No storage mount or hardware qualification is implied.
