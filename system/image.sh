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
printf '%s\n' 'dir /dev 0755 0 0' 'nod /dev/console 0600 0 0 c 5 1' 'nod /dev/kmsg 0600 0 0 c 1 11' 'nod /dev/fb0 0600 0 0 c 29 0' > "$out/cpio.txt"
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
    mkdir "$out/assets"
    for png in background logo tagline starting; do
        python3 -I "$sys/init/png.py" "$sys/init/assets/$png.png" "$out/assets/$png"
    done
    env -i PATH="$PATH" LC_ALL=C ASSETS="$out/assets" "$out/rustc/bin/rustc" --edition=2024 \
        --target x86_64-unknown-linux-musl -C panic=abort -C opt-level=s \
        "$sys/init/main.rs" -o "$out/init"
    readelf -hW "$out/init" | grep -F 'Advanced Micro Devices X86-64'
    readelf -lWd "$out/init" > "$out/elf.txt"
    if grep -Eq 'INTERP|NEEDED' "$out/elf.txt"; then exit 1; fi
    printf 'file /init %s 0755 0 0\n' "$out/init" >> "$out/cpio.txt"
fi
"$out/gen_init_cpio" -t 1704067200 -o "$out/initramfs.cpio" "$out/cpio.txt"
if [[ $mode == missing ]]; then
    echo 'd791dda517f1f24583c1417a4bbe066ea3170c7e3f421f2966c494ea0c4c4ec1  '"$out/initramfs.cpio" | sha256sum -c -
fi
python3 -I - "$out/initramfs.cpio" "$mode" <<'PY'
import stat,sys
from pathlib import Path
b=Path(sys.argv[1]).read_bytes(); pos=0; nodes=set(); init=False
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
    if h[1]==stat.S_IFCHR|0o600 and h[2:4]==[0,0]: nodes.add((name,*h[9:11]))
if init != (sys.argv[2]=='present'): sys.exit('Missing /init')
if nodes!={(b'dev/console',5,1),(b'dev/kmsg',1,11),(b'dev/fb0',29,0)} or any(b[pos:]): sys.exit('Bad device nodes or extra payload')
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
uki() { # name, menu title, command line
    printf 'ID=astitva\nPRETTY_NAME="%s"\n' "$2" > "$out/$1.os-release"
    printf '%s' "$3" > "$out/$1.cmdline"
    env -i PATH="$PATH" HOME="$out" python3 -I - "$out/python3-pefile/usr/lib/python3/dist-packages" \
        "$out/systemd-ukify/usr/bin/ukify" build --config=/dev/null --stub="$efi/linuxx64.efi.stub" \
        --linux="$k/bzImage" --initrd="$out/initramfs.cpio" --os-release="@$out/$1.os-release" \
        --cmdline="@$out/$1.cmdline" --uname="$(cat "$k/kernel.release")" --output="$out/$1.efi" <<'PY'
import runpy,sys
sys.path.insert(0,sys.argv[1]);sys.argv=sys.argv[2:];runpy.run_path(sys.argv[0],run_name='__main__')
PY
    python3 -I - "$out" "$k" "$1" <<'PY'
from pathlib import Path
import sys
out,k=map(Path,sys.argv[1:3]);name=sys.argv[3];sys.path.insert(0,str(out/'python3-pefile/usr/lib/python3/dist-packages'))
import pefile
pe=pefile.PE(str(out/(name+'.efi'))); sections={s.Name.rstrip(b'\0').decode():s.get_data()[:s.Misc_VirtualSize] for s in pe.sections}
for key,path in {'.linux':k/'bzImage','.initrd':out/'initramfs.cpio','.uname':k/'kernel.release','.osrel':out/(name+'.os-release'),'.cmdline':out/(name+'.cmdline')}.items():
    got=sections[key]; want=path.read_bytes()
    if key not in ('.linux','.initrd'): got=got.rstrip(b'\0\n');want=want.rstrip(b'\n')
    if got!=want: sys.exit('UKI mismatch: '+key)
PY
}
# The boot screen entry leaves the display to init; the other one shows kernel messages.
uki astitva-x64-a 'AstitvaOS' 'console=ttyS0,115200n8 vt.global_cursor_default=0 ASTITVA_SPLASH=1 rdinit=/init init=/init'
uki astitva-x64-a-messages 'AstitvaOS (show messages)' 'console=tty0 console=ttyS0,115200n8 rdinit=/init init=/init'
export PATH="$out/mtools/usr/bin:$PATH" MTOOLSRC=/dev/null
esp=$out/esp.fat
disk=$out/usb.img
truncate -s 256M "$disk"
sgdisk -n 1:2048:+240M -t 1:ef00 "$disk"
truncate -s 240M "$esp"
mkfs.fat -F 32 "$esp"
printf 'default astitva-x64-a.efi\ntimeout menu-force\neditor no\n' > "$out/loader.conf"
mmd -i "$esp" ::/EFI ::/EFI/BOOT ::/EFI/Linux ::/loader
put() { mcopy -i "$esp" "$1" "::$2"; mcopy -i "$esp" "::$2" - | cmp - "$1"; }
put "$loader" /EFI/BOOT/BOOTX64.EFI
for name in astitva-x64-a astitva-x64-a-messages; do put "$out/$name.efi" "/EFI/Linux/$name.efi"; done
put "$out/loader.conf" /loader/loader.conf
dd if="$esp" of="$disk" bs=1M seek=1 conv=notrunc status=none
cmp -n 251658240 "$esp" "$disk" 0 1048576
python3 -I - "$out" "$k" "$sys/inputs.lock" "$loader" "$mode" <<'PY'
import hashlib,json,sys
from pathlib import Path
out,k,lock,loader=map(Path,sys.argv[1:5])
def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
names=('astitva-x64-a','astitva-x64-a-messages')
data=dict(case=sys.argv[5],stub_sha256=sha(loader.with_name('linuxx64.efi.stub')),kernel_release=(k/'kernel.release').read_text().strip(),inputs=json.loads(lock.read_text()),
          config_sha256=sha(k/'config'),image_sha256=sha(out/'usb.img'),loader_sha256=sha(loader),
          uki_sha256={n:sha(out/(n+'.efi')) for n in names},initramfs_sha256=sha(out/'initramfs.cpio'),
          cmdline={n:(out/(n+'.cmdline')).read_text() for n in names},efi_path='/EFI/BOOT/BOOTX64.EFI')
(out/'manifest.json').write_text(json.dumps(data,indent=2)+'\n')
PY
