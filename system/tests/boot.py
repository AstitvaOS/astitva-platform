"""Validate a matched pair of USB images and replay one case at a time."""
import re

LIME = bytes((200, 249, 50))


def classify(case: str, serial: bytes, selected: bool, alive: bool) -> str:
    if case not in ('missing', 'present', 'noserial', 'splash'):
        raise ValueError('unsupported boot case')
    lines = serial.replace(b'\r\n', b'\n').splitlines()
    positive = case != 'missing'
    if (positive and not alive) or (not positive and (b'ASTITVA_INIT' in lines or b'ASTITVA_ALIVE' in lines)):
        return 'FAIL'
    if not selected or not lines:
        return 'UNVERIFIED'
    markers = []
    started = False
    unpacked = missing = expected = False
    for line in lines:
        if positive and line in (b'ASTITVA_INIT', b'ASTITVA_ALIVE'):
            if not started:
                return 'FAIL'
            markers.append(line)
            if markers != [b'ASTITVA_INIT', b'ASTITVA_ALIVE'][:len(markers)]:
                return 'FAIL'
        if positive and (b'Kernel panic - not syncing:' in line or b'rdinit=/init failed:' in line):
            return 'FAIL'
        # OVMF can hand off COM1 without a newline after clearing the menu.
        if not started:
            line = re.sub(rb'^.*\x1b\[2J\x1b\[0?1;0?1H(?=\[\s*0\.0+\] Linux version )', b'', line)
        line = re.sub(rb'^\[\s*\d+\.\d+\]\s*', b'', line)
        if line.startswith(b'Linux version '):
            if started or not re.match(rb'Linux version 6\.18\.71(?:\s|$)', line):
                return 'FAIL'
            started = True
        if b'Initramfs unpacking failed' in line:
            return 'FAIL'
        if started and line == b'Unpacking initramfs...':
            unpacked = True
        if unpacked and line == b'check access for rdinit=/init failed: -2, ignoring':
            missing = True
        if line.startswith(b'Kernel panic - not syncing: '):
            if not started:
                return 'UNVERIFIED'
            reason = line.split(b': ', 1)[1]
            if not reason.startswith((b'VFS: Unable to mount root fs', b'No working init found',
                                      b'Requested init /init failed')):
                return 'FAIL'
            if not missing:
                return 'UNVERIFIED'
            expected = True
    if positive:
        return 'PASS' if len(markers) == 2 else 'UNVERIFIED'
    return 'PASS' if expected else 'UNVERIFIED'


def console_lines(case, data):
    # Without COM1, init reports through the kernel log, which adds a timestamp.
    return re.sub(rb'(?m)^\[\s*\d+\.\d+\] (?=ASTITVA_)', b'', data) if case in ('noserial', 'splash') else data


def screen_has_text(ppm):
    # QEMU writes binary PPM: magic, size, depth, then RGB bytes.
    # The threshold is above the boot menu, so a leftover menu does not count.
    parts = ppm.split(b'\n', 3)
    return len(parts) == 4 and parts[0] == b'P6' and len(parts[3]) - parts[3].count(0) > 50000


def screen_has_brand(ppm):
    # Count pixels in the exact lime of the logo, which scaling leaves unchanged inside the leaf.
    parts = ppm.split(b'\n', 3)
    return len(parts) == 4 and parts[0] == b'P6' and parts[3].count(LIME) > 2000


def pair_matches(negative, positive):
    return ('init' not in negative and 'init' in positive and
            negative == {k: v for k, v in positive.items() if k != 'init'})


def entries(data):
    # Compare newc payloads, mode, ownership and device numbers, not inode IDs or padding.
    pos = 0
    result = {}
    while data[pos:pos + 6] == b'070701':
        fields = [int(data[pos+i:pos+i+8], 16) for i in range(6, 110, 8)]
        pos += 110
        name = data[pos:pos+fields[11]-1].decode().removeprefix('./')
        begin = (pos + fields[11] + 3) & ~3
        end = begin + fields[6]
        pos = (end + 3) & ~3
        if end > len(data) or name in result:
            raise ValueError('Invalid or duplicate archive entry')
        if name == 'TRAILER!!!':
            if any(data[pos:]):
                raise ValueError('Unexpected second archive')
            return result
        result[name] = (fields[1:4], fields[9:11], data[begin:end])
    raise ValueError('Invalid newc input')


def replay(image, run, cache, case, control=None):
    import hashlib
    import json
    import os
    import shutil
    import socket
    import subprocess
    import time
    from pathlib import Path

    def digest(path):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Not a regular input: {path}')
        with path.open('rb') as stream:
            return hashlib.file_digest(stream, 'sha256').hexdigest()

    lock = json.loads((Path(__file__).resolve().parents[1] / 'inputs.lock').read_text())
    manifest = json.loads((image / 'manifest.json').read_text())
    disk = image / 'usb.img'
    kind = 'missing' if case == 'missing' else 'present'
    if (manifest['case'] != kind or manifest['inputs'] != lock or
            manifest['kernel_release'] != '6.18.71' or digest(disk) != manifest['image_sha256']):
        raise ValueError('Stale or incompatible image')
    if kind == 'present':
        if control is None:
            raise ValueError('Provide the matching negative image directory')
        other = json.loads((control / 'manifest.json').read_text())
        if other['case'] != 'missing' or digest(control / 'usb.img') != other['image_sha256']:
            raise ValueError('Invalid negative control')
        for key in ('inputs', 'kernel_release', 'config_sha256', 'loader_sha256', 'stub_sha256', 'cmdline'):
            if other[key] != manifest[key]:
                raise ValueError('Pair mismatch: ' + key)
        for directory, meta in ((control, other), (image, manifest)):
            if (digest(directory / 'initramfs.cpio') != meta['initramfs_sha256'] or
                    any(digest(directory / f'{name}.efi') != want for name, want in meta['uki_sha256'].items())):
                raise ValueError('Stale UKI or initramfs')
        for name in manifest['uki_sha256']:
            if digest(control / f'{name}.os-release') != digest(image / f'{name}.os-release'):
                raise ValueError('OS identity mismatch')
        negative = entries((control / 'initramfs.cpio').read_bytes())
        positive = entries((image / 'initramfs.cpio').read_bytes())
        if not pair_matches(negative, positive) or positive['init'][0] != [0o100755, 0, 0]:
            raise ValueError('Archives must differ only by root-owned executable /init')
        if positive['init'][2] != (image / 'init').read_bytes():
            raise ValueError('Wrong /init payload')
    qemu = Path('/usr/bin/qemu-system-x86_64')
    if digest(qemu) != next(t['sha256'] for t in lock['tools'] if t['name'] == qemu.name):
        raise ValueError('QEMU drift')
    fw = {}
    for item in lock['sources']:
        if item['path'].endswith('.fd'):
            path = cache / item['path']
            if digest(path) != item['sha256']:
                raise ValueError('Firmware drift')
            fw[path.name] = path
    if os.geteuid() == 0 or any(',' in str(p) for p in (disk, run, cache)):
        raise ValueError('Require unprivileged user and comma-free paths')
    run.mkdir(mode=0o700)
    shutil.copyfile(fw['OVMF_VARS_4M.fd'], run / 'vars.fd')
    args = [str(qemu), '-machine', 'q35,accel=tcg', '-cpu', 'max', '-smp', '2', '-m', '4096',
            '-nodefaults', '-device', 'VGA', '-display', 'none', '-nic', 'none', '-no-reboot',
            '-drive', f"if=pflash,format=raw,readonly=on,file={fw['OVMF_CODE_4M.fd']}",
            '-drive', 'if=pflash,format=raw,file=vars.fd', '-device', 'qemu-xhci,id=xhci',
            '-drive', f'if=none,id=stick,format=raw,snapshot=on,file={disk}',
            '-device', 'usb-storage,bus=xhci.0,drive=stick,bootindex=1',
            '-qmp', 'unix:qmp.sock,server=on,wait=off']
    if case in ('noserial', 'splash'):
        # Leave COM1 absent but selected, and copy the kernel log to COM2 for the test.
        # Linux has one ttyS console, held by ttyS0, so COM2 needs an early console.
        args += ['-serial', 'none', '-chardev', 'file,id=log,path=serial.log',
                 '-device', 'isa-serial,chardev=log,iobase=0x2f8,irq=3', '-smbios',
                 'type=11,value=io.systemd.stub.kernel-cmdline-extra=earlycon=uart8250,,io,,0x2f8,,115200n8 keep_bootcon']
    else:
        args += ['-serial', 'file:serial.log']
    (run / 'argv.json').write_text(json.dumps(args, indent=2))
    serial = run / 'serial.log'
    selected = False
    result = dict(case=case, image_sha256=manifest['image_sha256'],
                  kernel_release=manifest['kernel_release'], status='UNVERIFIED',
                  reason='Menu not confirmed', marker_count=0,
                  evidence=['argv.json', 'qemu.log', 'serial.log', 'menu.ppm', 'screen.ppm'])
    with (run / 'qemu.log').open('wb') as log, socket.socket(socket.AF_UNIX) as sock:
        vm = subprocess.Popen(args, cwd=run, stdout=log, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 90
            while not (run / 'qmp.sock').exists():
                if vm.poll() is not None or time.monotonic() >= deadline:
                    raise TimeoutError('QMP unavailable')
                time.sleep(.1)
            sock.settimeout(5)
            sock.connect(str(run / 'qmp.sock'))
            with sock.makefile('rb') as stream:
                events = []
                def qmp(op, **kwargs):
                    sock.sendall(json.dumps({'execute': op, 'arguments': kwargs}).encode() + b'\n')
                    while True:
                        msg = json.loads(stream.readline())
                        if 'event' in msg:
                            events.append(msg['event'])
                        if 'error' in msg:
                            raise ValueError(msg['error'])
                        if 'return' in msg:
                            return msg['return']
                if 'QMP' not in json.loads(stream.readline()):
                    raise ValueError('Invalid greeting')
                qmp('qmp_capabilities')
                while time.monotonic() < deadline:
                    time.sleep(2)
                    qmp('screendump', filename='frame.ppm')
                    frame = run / 'frame.ppm'
                    frame.replace(run / 'menu.ppm')
                    confirm = run / 'confirm-menu'
                    if (confirm.is_file() and confirm.read_text().strip() == digest(run / 'menu.ppm')
                            and time.monotonic() < deadline):
                        selected = True
                        break
                if selected:
                    qmp('query-status')
                    events.clear()
                    # The boot screen is the first menu entry, kernel messages the second.
                    for key in ['ret'] if case == 'splash' else ['down', 'ret']:
                        qmp('send-key', keys=[{'type': 'qcode', 'data': key}])
                        time.sleep(.5)
                    start = time.monotonic()
                    timeline = {}
                    alive = False
                    while vm.poll() is None and time.monotonic() - start < 120:
                        data = console_lines(case, serial.read_bytes())
                        elapsed = time.monotonic() - start
                        for token in ('ASTITVA_INIT', 'ASTITVA_ALIVE'):
                            if token.encode() in data.splitlines():
                                timeline.setdefault(token, elapsed)
                        if b'Kernel panic - not syncing:' in data:
                            time.sleep(1)
                            break
                        if kind == 'present' and elapsed - timeline.get('ASTITVA_INIT', elapsed) >= 10:
                            state = qmp('query-status')
                            timeline['observed_until'] = time.monotonic() - start
                            alive = state['running'] and vm.poll() is None
                            break
                        time.sleep(.1)
                    data = console_lines(case, serial.read_bytes())
                    status = classify(case, data, True, alive)
                    visible = False
                    if vm.poll() is None:
                        qmp('screendump', filename='screen.ppm')
                        visible = (screen_has_brand if case == 'splash' else screen_has_text)((run / 'screen.ppm').read_bytes())
                    if status == 'PASS' and not visible:
                        status = 'FAIL'
                    if 'RESET' in events or 'SHUTDOWN' in events:
                        status = 'FAIL'
                    success = 'Expected missing-init panic' if case == 'missing' else 'PID 1 markers and 10s QMP liveness'
                    result.update(status=status, marker_count=data.splitlines().count(b'ASTITVA_INIT'),
                                  elapsed_seconds=timeline, qmp_events=events, running=alive, screen_ok=visible,
                                  reason={'PASS':success, 'FAIL':'Unexpected serial, screen or VM state',
                                          'UNVERIFIED':'Insufficient kernel evidence'}[status])
        except (OSError, ValueError) as exc:
            result['reason'] = str(exc)
        finally:
            if vm.poll() is None:
                vm.terminate()
                try:
                    vm.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    vm.kill()
                    vm.wait()
            (run / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(result['status'], result['reason'])
    return {'PASS': 0, 'FAIL': 1, 'UNVERIFIED': 2}[result['status']]


if __name__ == '__main__':
    import os
    import sys
    from pathlib import Path
    if len(sys.argv) not in (4, 5) or sys.argv[3] not in ('missing', 'present', 'noserial', 'splash') or not os.getenv('INPUTS'):
        sys.exit(2)
    try:
        sys.exit(replay(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).absolute(),
                        Path(os.environ['INPUTS']).resolve(), sys.argv[3],
                        Path(sys.argv[4]).resolve() if len(sys.argv) == 5 else None))
    except (OSError, KeyError, ValueError) as exc:
        print('BLOCKED:', exc, file=sys.stderr)
        sys.exit(2)
