"""Classify the negative control separately from any successful userspace boot."""
import re


def classify(case: str, serial: bytes, selected: bool, alive: bool) -> str:
    if case != 'missing':
        raise ValueError('unsupported boot case')
    lines = serial.replace(b'\r\n', b'\n').splitlines()
    if b'ASTITVA_INIT' in lines:
        return 'FAIL'
    if not selected or not lines:
        return 'UNVERIFIED'
    started = False
    unpacked = missing = expected = False
    for line in lines:
        # OVMF can hand off COM1 without a newline after clearing the menu.
        if not started:
            line = re.sub(rb'^.*\x1b\[2J\x1b\[0?1;0?1H(?=\[\s*0\.0+\] Linux version )', b'', line)
        line = re.sub(rb'^\[\s*\d+\.\d+\]\s*', b'', line)
        if line.startswith(b'Linux version '):
            if started or not re.match(rb'Linux version 6\.18\.70(?:\s|$)', line):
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
    return 'PASS' if expected else 'UNVERIFIED'


def replay(image, run, cache):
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
    if (manifest['case'] != 'missing' or manifest['inputs'] != lock or
            manifest['kernel_release'] != '6.18.70' or digest(disk) != manifest['image_sha256']):
        raise ValueError('Stale or incompatible image')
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
            '-serial', 'file:serial.log', '-qmp', 'unix:qmp.sock,server=on,wait=off']
    (run / 'argv.json').write_text(json.dumps(args, indent=2))
    serial = run / 'serial.log'
    selected = False
    result = dict(case='missing', image_sha256=manifest['image_sha256'],
                  kernel_release=manifest['kernel_release'], status='UNVERIFIED',
                  reason='Menu not confirmed', marker_count=0,
                  evidence=['argv.json', 'qemu.log', 'serial.log', 'menu.ppm'])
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
                def qmp(op, **kwargs):
                    sock.sendall(json.dumps({'execute': op, 'arguments': kwargs}).encode() + b'\n')
                    while True:
                        msg = json.loads(stream.readline())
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
                    qmp('send-key', keys=[{'type': 'qcode', 'data': 'ret'}])
                    deadline = time.monotonic() + 120
                    while vm.poll() is None and time.monotonic() < deadline:
                        if b'Kernel panic - not syncing:' in serial.read_bytes():
                            time.sleep(1)
                            break
                        time.sleep(.25)
                    data = serial.read_bytes()
                    status = classify('missing', data, True, vm.poll() is None)
                    result.update(status=status, marker_count=data.splitlines().count(b'ASTITVA_INIT'),
                                  reason={'PASS':'Expected missing-init panic', 'FAIL':'Unexpected serial evidence',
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
    if len(sys.argv) != 4 or sys.argv[3] != 'missing' or not os.getenv('INPUTS'):
        sys.exit(2)
    try:
        sys.exit(replay(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).absolute(),
                        Path(os.environ['INPUTS']).resolve()))
    except (OSError, KeyError, ValueError) as exc:
        print('BLOCKED:', exc, file=sys.stderr)
        sys.exit(2)
