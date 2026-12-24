#!/usr/bin/env bash
# Assemble the missing-init control or Rust PID 1 image using only pre-fetched inputs.
set -euo pipefail
umask 077
export PATH=/usr/sbin:/usr/bin:/bin LC_ALL=C TZ=UTC
[[ $# == 4 && ( $4 == missing || $4 == present ) && $EUID != 0 ]] || exit 2
mode=$4
sys=$(realpath "$(dirname "$0")")
cache=$(realpath -e "$1")
k=$(realpath -e "$2")
out=$(realpath -m "$3")
[[ $out =~ ^/[a-zA-Z0-9_./+-]+$ && ! -e $3 && ! -L $3 && $out != "$cache"/* ]] || exit 2
linux=linux-6.18.71
python3 -I - "$sys/inputs.lock" "$cache" "$k" "$mode" <<'PY'
import hashlib,json,shutil,subprocess,sys
from pathlib import Path
lock=json.loads(Path(sys.argv[1]).read_text())
def check(p,want):
    if not p.is_file() or p.is_symlink(): sys.exit(f'Not a regular input: {p}')
    with p.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=want: sys.exit(f'Digest mismatch: {p}')
for src in lock['sources']:
    check(Path(sys.argv[2])/src['path'],src['sha256'])
if sys.argv[4]=='present':
    for src in lock['rust']['components']:
        check(Path(sys.argv[2])/src['path'],src['sha256'])
for tool in lock['tools']:
    check(Path(shutil.which(tool['name'])).resolve(),tool['sha256'])
    if subprocess.check_output(['dpkg-query','-W','-f=${Version}',tool['package']],text=True)!=tool['version']:
        sys.exit('Package mismatch: '+tool['package'])
for name,digest in lock['kernel'].items(): check(Path(sys.argv[3])/name,digest)
PY
mkdir "$out"
# Pack with the kernel's own tool, so entries, order and times are all fixed here.
env -i PATH="$PATH" tar -xJOf "$cache/linux/6.18.71/$linux.tar.xz" "$linux/usr/gen_init_cpio.c" > "$out/gen_init_cpio.c"
cc -O1 -o "$out/gen_init_cpio" "$out/gen_init_cpio.c"
printf '%s\n' 'dir /dev 0755 0 0' 'nod /dev/console 0600 0 0 c 5 1' 'nod /dev/kmsg 0600 0 0 c 1 11' > "$out/cpio.txt"
if [[ $mode == present ]]; then
    # Unpack official components locally; no installer or global toolchain changes.
    rust=$cache/rust/1.100.1
    for part in rustc x86_64-unknown-linux-gnu x86_64-unknown-linux-musl; do
        mkdir "$out/$part"
        archive=rust-std-1.100.1-$part
        component=rust-std-$part
        if [[ $part == rustc ]]; then
            archive=rustc-1.100.1-x86_64-unknown-linux-gnu
            component=rustc
        fi
        env -i PATH="$PATH" tar -xJf "$rust/$part/$archive.tar.xz" -C "$out/$part" \
            --strip-components=2 --no-same-owner "$archive/$component"
    done
    for target in x86_64-unknown-linux-{gnu,musl}; do
        cp -a "$out/$target/lib/rustlib/$target/." "$out/rustc/lib/rustlib/$target/"
    done
    "$out/rustc/bin/rustc" --version | grep -F 'rustc 1.100.1 '
    env -i PATH="$PATH" LC_ALL=C "$out/rustc/bin/rustc" --edition=2024 \
        --target x86_64-unknown-linux-musl -C panic=abort -C opt-level=s \
        "$sys/init/main.rs" -o "$out/init"
    readelf -hW "$out/init" | grep -F 'Advanced Micro Devices X86-64'
    readelf -lWd "$out/init" > "$out/elf.txt"
    if grep -Eq 'INTERP|NEEDED' "$out/elf.txt"; then exit 1; fi
    printf 'file /init %s 0755 0 0\n' "$out/init" >> "$out/cpio.txt"
fi
"$out/gen_init_cpio" -t 1704067200 -o "$out/initramfs.cpio" "$out/cpio.txt"
if [[ $mode == missing ]]; then
    echo '0e3ebd0f456e795a4f3e63d38a750e72f2034ac166452dc5f0fcffbcf36f44fc  '"$out/initramfs.cpio" | sha256sum -c -
fi
python3 -I - "$out/initramfs.cpio" "$mode" <<'PY'
import stat,sys
from pathlib import Path
b=Path(sys.argv[1]).read_bytes(); pos=0; console=False; kmsg=False; init=False
while True:
    if b[pos:pos+6]!=b'070701': sys.exit('Invalid newc header')
    h=[int(b[pos+i:pos+i+8],16) for i in range(6,110,8)]
    pos+=110
    name=b[pos:pos+h[11]-1].removeprefix(b'./')
    payload=(pos+h[11]+3)&~3; pos=(payload+h[6]+3)&~3
    if name==b'TRAILER!!!': break
    if name==b'init':
        if init or sys.argv[2]!='present' or h[1]!=(stat.S_IFREG|0o755) or h[2:4]!=[0,0]:
            sys.exit('Unexpected /init or wrong metadata')
        if b[payload:payload+h[6]]!=Path(sys.argv[1]).with_name('init').read_bytes():
            sys.exit('Wrong init payload')
        init=True
    if name in (b'sbin/init',b'bin/init',b'etc/init',b'bin/sh'): sys.exit('Unexpected init or shell')
    if name==b'dev/console': console=h[1]==stat.S_IFCHR|0o600 and h[2:4]==[0,0] and h[9:11]==[5,1]
    if name==b'dev/kmsg': kmsg=h[1]==stat.S_IFCHR|0o600 and h[2:4]==[0,0] and h[9:11]==[1,11]
if init != (sys.argv[2]=='present'): sys.exit('Missing /init')
if not console or not kmsg or any(b[pos:]): sys.exit('Bad console, kmsg or extra payload')
PY
while read -r name deb; do
    mkdir "$out/$name"
    dpkg-deb -x "$deb" "$out/$name"
done < <(python3 -I - "$sys/inputs.lock" "$cache" <<'PY'
import json,sys
from pathlib import Path
for entry in json.loads(Path(sys.argv[1]).read_text())['sources']:
    path=Path(sys.argv[2])/entry['path']
    if path.suffix=='.deb': print(path.parents[1].name,path)
PY
)
efi=$out/systemd-boot-efi/usr/lib/systemd/boot/efi
loader=$efi/systemd-bootx64.efi
uki=$out/astitva-x64-a.efi
printf 'ID=astitva\nPRETTY_NAME="AstitvaOS K03-K04"\n' > "$out/os-release"
printf '%s' 'console=tty0 console=ttyS0,115200n8 rdinit=/init init=/init' > "$out/cmdline"
env -i PATH="$PATH" HOME="$out" python3 -I - "$out/python3-pefile/usr/lib/python3/dist-packages" \
    "$out/systemd-ukify/usr/bin/ukify" build --config=/dev/null --stub="$efi/linuxx64.efi.stub" \
    --linux="$k/bzImage" --initrd="$out/initramfs.cpio" --os-release="@$out/os-release" \
    --cmdline="@$out/cmdline" --uname="$(cat "$k/kernel.release")" --output="$uki" <<'PY'
import runpy,sys
sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name='__main__')
PY
python3 -I - "$out" "$k" "$uki" <<'PY'
from pathlib import Path
import sys
out,k,uki=map(Path,sys.argv[1:]);sys.path.insert(0,str(out/'python3-pefile/usr/lib/python3/dist-packages'))
import pefile
pe=pefile.PE(str(uki)); sections={s.Name.rstrip(b'\0').decode():s.get_data()[:s.Misc_VirtualSize] for s in pe.sections}
for key,path in {'.linux':k/'bzImage','.initrd':out/'initramfs.cpio','.uname':k/'kernel.release','.osrel':out/'os-release','.cmdline':out/'cmdline'}.items():
    got=sections[key]; want=path.read_bytes()
    if key not in ('.linux','.initrd'): got=got.rstrip(b'\0\n');want=want.rstrip(b'\n')
    if got!=want: sys.exit('UKI mismatch: '+key)
PY
export PATH="$out/mtools/usr/bin:$PATH" MTOOLSRC=/dev/null
esp=$out/esp.fat
disk=$out/usb.img
truncate -s 256M "$disk"
sgdisk -n 1:2048:+240M -t 1:ef00 "$disk"
truncate -s 240M "$esp"
mkfs.fat -F 32 "$esp"
printf 'timeout menu-force\neditor no\n' > "$out/loader.conf"
mmd -i "$esp" ::/EFI ::/EFI/BOOT ::/EFI/Linux ::/loader
put() { mcopy -i "$esp" "$1" "::$2"; mcopy -i "$esp" "::$2" - | cmp - "$1"; }
put "$loader" /EFI/BOOT/BOOTX64.EFI
put "$uki" /EFI/Linux/astitva-x64-a.efi
put "$out/loader.conf" /loader/loader.conf
dd if="$esp" of="$disk" bs=1M seek=1 conv=notrunc status=none
cmp -n 251658240 "$esp" "$disk" 0 1048576
python3 -I - "$out" "$k" "$sys/inputs.lock" "$loader" "$mode" <<'PY'
import hashlib,json,sys
from pathlib import Path
out,k,lock,loader=map(Path,sys.argv[1:5])
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
data=dict(case=sys.argv[5],stub_sha256=sha(loader.with_name('linuxx64.efi.stub')),kernel_release=(k/'kernel.release').read_text().strip(),inputs=json.loads(lock.read_text()),
          config_sha256=sha(k/'config'),image_sha256=sha(out/'usb.img'),loader_sha256=sha(loader),
          uki_sha256=sha(out/'astitva-x64-a.efi'),initramfs_sha256=sha(out/'initramfs.cpio'),
          cmdline=(out/'cmdline').read_text(),efi_path='/EFI/BOOT/BOOTX64.EFI',uki_path='/EFI/Linux/astitva-x64-a.efi')
(out/'manifest.json').write_text(json.dumps(data,indent=2)+'\n')
PY
