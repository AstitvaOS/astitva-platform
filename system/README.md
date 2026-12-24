# x86-64 UEFI and Rust PID 1

The `missing` image deliberately omits `/init`. The `present` image adds only a minimal static Rust PID 1. Kernel messages go to the screen and COM1. Init writes its markers to COM1. If COM1 is absent, writes to `/dev/console` fail and init uses the kernel log, which reaches the screen. Neither unsigned test image is an installer or a usable operating system. Only run with an unprivileged account and disposable output directories, not physical disks. Use Ubuntu 24.04 amd64 with the packages and hashes in `inputs.lock`, plus Buildroot host prerequisites. The inputs directory must be trusted and outside the checkout. Do not put archives, generated firmware variables or build outputs in Git.

## Permanent cache

Keep the layout specified by `inputs.lock` under `$INPUTS`. The Buildroot .sign file is a signed checksum message, not a signature directly over the compressed tar. Verify the published signer independently, the message with gpgv and the archive against its signed SHA-256. Store the exported public keyring at `buildroot/2025.02.21/release.gpg`. The four Ubuntu packages are cached from signed APT metadata and extracted locally without installing systemd. Keep the stock OVMF code and variable template read-only.

For **explicit online acquisition only**, from a clean verified Buildroot 2025.02.21 source tree at `$BR`, with `$WORK` a fresh absolute path and `$SYSTEM` the absolute path to this directory:

```bash
export BR2_DL_DIR="$INPUTS/buildroot/2025.02.21/dl"
make -C "$BR" O="$WORK" BR2_DEFCONFIG="$SYSTEM/buildroot/x86_64_defconfig" defconfig
make -C "$BR" O="$WORK" source
```

Buildroot checks dependency archive hashes and reuses cached downloads. The image build uses only a local file mirror and cache. Preserve the `dl` tree between runs. Changing versions requires a reviewed lock update. Runs still need the matching host build tools; this is not a self-contained compiler distribution.

## Offline build and manual replay

From the project root set `INPUTS` (exported absolute cache root), `KERNEL` (verified boot-profile artifacts) and `OUT` (empty private directory). Choose simple paths without spaces or commas. The build deliberately disables Buildroot's auto-generated init. A missing console or any shell/init fallback invalidates the control.

```bash
export INPUTS
python3 -I system/tests/boot_test.py
bash system/image.sh "$INPUTS" "$KERNEL" "$OUT/negative" missing
python3 -I system/tests/boot.py "$OUT/negative" "$OUT/replay" missing
```

For a negative-only packaging rerun, set `K03_CPIO` to a previously built `rootfs.cpio` matching the reference digest in `image.sh`. Leave it unset for a fresh Buildroot build.

Within 90 seconds inspect `menu.ppm` in a second terminal. Only after seeing the highlighted **AstitvaOS K03-K04** entry in systemd-boot, confirm the reviewed frame. Save a copy before inspecting it; the runner refreshes the screenshot. From the replay directory:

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
unset K03_CPIO
bash system/image.sh "$INPUTS" "$KERNEL" "$OUT/positive" present
python3 -I system/tests/boot.py "$OUT/positive" "$OUT/run-positive" present "$OUT/negative"
python3 -I system/tests/boot.py "$OUT/positive" "$OUT/run-noserial" noserial "$OUT/negative"
python3 -I system/tests/boot.py "$OUT/negative" "$OUT/run-negative" missing
```

`noserial` boots the same positive image without COM1 and applies the same marker and liveness checks to the kernel log. The test adds a log on COM2 through an SMBIOS string; the image is unchanged.

Confirm the selected menu frame separately for each replay. Use fresh run directories. The positive case checks the paired manifests, kernel inputs, bootloader, stub, OS identity, command line, and parsed newc content and device metadata. Only the root-owned executable `/init` (0755) may differ. The positive test requires exactly one `ASTITVA_INIT` followed by one `ASTITVA_ALIVE`, no panic or reset, and a running VM ten seconds after the first marker. Marker times are host observations relative to menu selection, not kernel timestamps. The runner stops its test VM after measurement. All three cases must pass; neither marker commits a boot slot. No storage mount or hardware qualification is implied.
