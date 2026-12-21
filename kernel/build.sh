#!/usr/bin/env bash
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin LC_ALL=C TZ=UTC
[[ $# == 3 && $1 == /* && $2 == /* && ( $3 == baseline || $3 == boot ) && $EUID != 0 ]] || {
    echo 'Usage (unprivileged): bash kernel/build.sh /inputs /new-output baseline|boot' >&2
    exit 2
}
inputs=$(realpath -e "$1")
dest=$(realpath -m "$2")
kernel=$(realpath "$(dirname "$0")")
[[ ! -e $2 && ! -L $2 && $dest =~ ^/[a-zA-Z0-9_./+-]+$ && $dest != "$inputs"/* ]] || exit 2
pkg-config --exists libelf openssl
archive=$inputs/linux-6.18.70.tar.xz
signer=$(python3 -I - "$kernel/inputs.lock" "$archive" <<'PY'
import hashlib, json, shutil, subprocess, sys

def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

with open(sys.argv[1]) as f:
    lock = json.load(f)
source = lock['sources'][0]
if digest(sys.argv[2]) != source['sha256']:
    sys.exit('source digest mismatch')
for tool in lock['tools']:
    name = tool['name']
    path = shutil.which(name)
    if not path or digest(path) != tool['sha256']:
        sys.exit('tool mismatch: ' + name)
for name, version in lock['packages'].items():
    if subprocess.check_output(['dpkg-query', '-W', '-f=${Version}', name], text=True) != version:
        sys.exit('package mismatch: ' + name)
print(source['signer_fingerprint'])
PY
)
env -i PATH="$PATH" LC_ALL=C xz -dc "$archive" | gpgv --keyring "$inputs/release.gpg" --status-fd 1 "${archive%.xz}.sign" - |
    awk -v key="$signer" '$2=="VALIDSIG" && ($3==key || $NF==key) {ok=1} END {exit !ok}'
mkdir -- "$dest"
src=$dest/source obj=$dest/objects
mkdir "$src" "$obj"
env -i PATH="$PATH" LC_ALL=C tar -xJf "$archive" -C "$src" --strip-components=1 --no-same-owner
maps="-ffile-prefix-map=$src=/usr/src/linux -ffile-prefix-map=$obj=/usr/src/build"
kmake() {
    env -i PATH="$PATH" LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1704067200 \
        KBUILD_BUILD_TIMESTAMP='Mon Jan 1 00:00:00 UTC 2024' KBUILD_BUILD_USER=builder \
        KBUILD_BUILD_HOST=localhost KBUILD_BUILD_VERSION=1 LOCALVERSION= \
        KCFLAGS="$maps" KAFLAGS="$maps" ARCH=x86 make --no-print-directory -C "$src" O="$obj" "$@"
}
echo "Building $dest; log: $dest/build.log"
trap 'tail -30 "$dest/build.log" >&2' ERR
kmake x86_64_defconfig > "$dest/build.log" 2>&1
if [[ $3 == boot ]]; then
    fragments=("$kernel/fragments/common.config" "$kernel/fragments/x86_64.config")
    (cd "$obj" && env -i PATH="$PATH" LC_ALL=C sh "$src/scripts/kconfig/merge_config.sh" \
        -m -O "$obj" "$obj/.config" "${fragments[@]}") >> "$dest/build.log" 2>&1
    kmake olddefconfig >> "$dest/build.log" 2>&1
    check_config() {
        python3 -I "$kernel/tests/config.py" "$obj/.config"
        for fragment in "${fragments[@]}"; do
            while IFS= read -r setting || [[ -n $setting ]]; do
                case $setting in CONFIG_*=*|'# CONFIG_'*' is not set') ;; *) continue ;; esac
                grep -Fxq -- "$setting" "$obj/.config" || {
                    echo "Unresolved setting: $setting" >&2
                    return 1
                }
            done < "$fragment"
        done
    }
    check_config
fi
kmake -j2 bzImage >> "$dest/build.log" 2>&1
if [[ $3 == boot ]]; then check_config; fi
kmake -s kernelrelease > "$dest/kernel.release" 2>> "$dest/build.log"
cp "$obj/arch/x86/boot/bzImage" "$dest/bzImage"
cp "$obj/.config" "$dest/config"
(cd "$dest"; sha256sum bzImage config kernel.release > sha256sums)
