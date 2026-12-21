# x86-64 UEFI negative control

This experimental, unsigned test is intentionally missing `/init`. It is not an installation image. Only run with an unprivileged account and disposable output directories, not physical disks. Use Ubuntu 24.04 amd64 with the packages and hashes in `inputs.lock`, plus Buildroot host prerequisites. The inputs directory must be trusted and outside the checkout. Do not put archives, generated firmware variables or build outputs in Git.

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

For a packaging-only rerun, set `K03_CPIO` to a previously built `rootfs.cpio` matching the reference digest in `image.sh`. Leave it unset for a fresh Buildroot build.

Within 90 seconds inspect `menu.ppm` in a second terminal. Only after seeing the highlighted **AstitvaOS K03-K04** entry in systemd-boot, confirm the reviewed frame. Save a copy before inspecting it; the runner refreshes the screenshot. From the replay directory:

```bash
cp menu.ppm inspected.ppm
# Inspect inspected.ppm, then acknowledge only if correct:
sha256sum inspected.ppm | cut -d' ' -f1 > confirm-menu
```

Only a matching frame triggers Return. QEMU uses TCG, fresh firmware variables, a snapshot disk and no network. Require Linux 6.18.70 startup, initramfs unpacking and `rdinit=/init` failing with `-2` (not found), followed by the missing-init or no-root panic and zero `ASTITVA_INIT` markers within 120 seconds. Exit 0 is a successful negative control, not a working userspace. Exit 1 means failure and exit 2 means blocked or unverified. Retain `result.json`, `argv.json`, the menu and serial logs for review.
