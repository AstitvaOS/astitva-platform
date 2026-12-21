#!/usr/bin/env bash
set -euo pipefail
umask 077
export PATH=/usr/bin:/bin LC_ALL=C TZ=UTC
[[ $# == 3 && $1 == /* && $2 == /* && ( $3 == baseline || $3 == boot ) && $EUID != 0 ]] || exit 2
inputs=$(realpath -e "$1")
out=$(realpath -m "$2")
profile=$3
[[ ! -e $2 && ! -L $2 && $out =~ ^/[a-zA-Z0-9_./+-]+$ && $out != "$inputs"/* ]] || exit 2
command -v cmp >/dev/null
kernel=$(realpath "$(dirname "$0")/..")
mkdir -- "$out"
[[ -f $kernel/build.sh ]] || { echo 'FAIL: missing kernel builder' >&2; exit 1; }
mkdir "$out/bad-lock" "$out/longer-path"
cp "$kernel/build.sh" "$out/bad-lock/"
python3 -I - "$kernel/inputs.lock" > "$out/bad-lock/inputs.lock" <<'PY'
import json, sys
with open(sys.argv[1]) as f:
    lock = json.load(f)
lock['sources'][0]['sha256'] = '0' * 64
json.dump(lock, sys.stdout)
PY
if bash "$out/bad-lock/build.sh" "$inputs" "$out/rejected" "$profile" > "$out/rejection.log" 2>&1; then
    echo 'FAIL: bad source digest accepted' >&2
    exit 1
fi
grep -F 'source digest mismatch' "$out/rejection.log"
test ! -e "$out/rejected"
# Neither inherited archive options nor a custom tool path should change the build.
export TAR_OPTIONS=--exclude=Makefile XZ_DEFAULTS=--invalid-k01-option
for dest in "$out/a" "$out/longer-path/b"; do
    bash "$kernel/build.sh" "$inputs" "$dest" "$profile"
    (cd "$dest"; sha256sum -c sha256sums)
done
for f in bzImage config kernel.release; do
    test -s "$out/a/$f"
    cmp "$out/a/$f" "$out/longer-path/b/$f"
done
cat "$out/a/sha256sums"
echo 'PASS: source rejection and byte-identical clean builds'
