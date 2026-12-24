# Reproducible x86-64 Linux builds

Build upstream Linux 6.18.71 `x86_64_defconfig` as an unprivileged user on Ubuntu 24.04 amd64. This creates a test kernel only. It does not install or boot anything. No root privileges, network access during compilation, or hardware devices are required.

## Inputs

Use a trusted, read-only directory outside the repository. Put these files there:

- `linux-6.18.71.tar.xz` and `linux-6.18.71.tar.sign` from [kernel.org](https://cdn.kernel.org/pub/linux/kernel/v6.x/).
- `release.gpg`, a binary OpenPGP export of the independently authenticated stable release public key, fingerprint `647F28654894E3BD457199BE38DBBDC86092693E`. Follow the [kernel.org signature guide](https://www.kernel.org/signature.html). Never trust a replacement key merely because it accompanied an archive.

Use clean system tools (`/usr/bin:/bin`), Python 3.11+, GCC, binutils, make, flex, bison, bc, Perl, pkg-config, libelf-dev, libssl-dev, xz-utils, tar, gzip, coreutils, diffutils (`cmp`) and gpgv. `inputs.lock` specifies the selected binary digests and package versions. A mismatch stops the build. Review toolchain updates and regenerate affected pins only from trusted packages; do not downgrade system packages to match the reference. These checks do not pin every shared library or guarantee identical results across arbitrary hosts.

## Run from the repository root

Choose absolute paths without spaces, outside the checkout. The resolved output path may contain only ASCII letters, digits, `/`, `.`, `_`, `+` and `-`. OUTPUT must not exist; its parent must exist. Each build retains its own source and object trees. Allow several GiB free.

```bash
INPUTS=/absolute/path/to/verified-inputs
OUTPUT=/absolute/path/to/new-output
bash kernel/tests/repro.sh "$INPUTS" "$OUTPUT" baseline
```

First the test changes the expected digest in a temporary copy of the lock. `source digest mismatch` is expected only for this negative control. The test also sets disruptive tar and xz options to confirm that the builder ignores them. The two real builds verify the digest, toolchain and detached signature over the uncompressed tar before extracting. Both run `make -j2 bzImage`. Check `a/build.log` and `longer-path/b/build.log` for progress. Success requires each checksum file to verify and `cmp` to find identical `bzImage`, `config` and `kernel.release`. The log and intermediate trees are not compared.

For one fresh build without a reproducibility claim:

```bash
bash kernel/build.sh "$INPUTS" /absolute/path/to/new-single-build baseline
```

## Boot profile

`baseline` keeps the upstream configuration. `boot` starts with that same configuration and merges `fragments/common.config` followed by `fragments/x86_64.config` using Linux's `merge_config.sh` and `olddefconfig`. The resolved configuration is checked before and after compilation. Required drivers must be built in, not modules. The kernel uses an external initramfs and does not force its own command line.

```bash
python3 -I kernel/tests/config.py --self-test
bash kernel/tests/repro.sh "$INPUTS" /absolute/path/to/new-boot-output boot
python3 -I kernel/tests/config.py /absolute/path/to/new-boot-output/a/config
```

The checks cover EFI stub support, serial console, USB storage including UAS, GPT, FAT/exFAT, input, a text console on the firmware display and early userspace prerequisites. They do not prove firmware boot, storage mounting or hardware compatibility. No bootloader or `/init` is included here.
