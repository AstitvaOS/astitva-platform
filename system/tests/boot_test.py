import runpy
from pathlib import Path

classify = runpy.run_path(str(Path(__file__).resolve().with_name('boot.py')))['classify']
start = b'[    0.000000] Linux version 6.18.71 (builder@localhost)\r\n'
unpack = b'[    1.5] Unpacking initramfs...\r\n'
missing = b'[    1.9] check access for rdinit=/init failed: -2, ignoring\r\n'
panic = start + unpack + missing + b'Kernel panic - not syncing: VFS: Unable to mount root fs on unknown-block(0,0)\r\n'
assert classify('missing', panic, True, False) == 'PASS'
assert classify('missing', panic, False, False) != 'PASS'
assert classify('missing', b'', True, False) == 'UNVERIFIED'
assert classify('missing', start, True, True) == 'UNVERIFIED'
assert classify('missing', panic + b'ASTITVA_INIT\n', True, False) == 'FAIL'
assert classify('missing', panic.replace(b'6.18.71', b'6.18.711'), True, False) != 'PASS'
assert classify('missing', start + b'Kernel panic - not syncing: fatal exception', True, False) == 'FAIL'
assert classify('missing', b'Kernel panic - not syncing: No working init found.', True, False) != 'PASS'
menu = b'AstitvaOS K03-K04\x1b[2J\x1b[01;01H'
assert classify('missing', menu + panic, True, False) == 'PASS'
assert classify('missing', menu + panic.replace(b'6.18.71', b'6.18.72'), True, False) == 'FAIL'
assert classify('missing', b'menu text ' + panic, True, False) != 'PASS'
assert classify('missing', panic.replace(missing, b''), True, False) != 'PASS'
assert classify('missing', panic.replace(unpack, b''), True, False) != 'PASS'
assert classify('missing', panic.replace(b'-2,', b'-13,'), True, False) != 'PASS'
assert classify('missing', panic.replace(missing, b'Initramfs unpacking failed: invalid magic\n' + missing), True, False) == 'FAIL'
assert classify('missing', panic + b'ASTITVA_ALIVE\n', True, False) == 'FAIL'
print('PASS: 16 missing-init controls')

init = b'ASTITVA_INIT\r\n'
live = b'ASTITVA_ALIVE\r\n'
serial = start + init + live
assert classify('present', serial, True, True) == 'PASS'
assert classify('present', menu + start + unpack + init + live, True, True) == 'PASS'
assert classify('present', serial, True, False) == 'FAIL'
assert classify('present', serial, False, True) != 'PASS'
assert classify('present', start + init, True, True) != 'PASS'
assert classify('present', start + live + init, True, True) == 'FAIL'
assert classify('present', serial + init, True, True) == 'FAIL'
assert classify('present', serial + live, True, True) == 'FAIL'
assert classify('present', serial.replace(init, b'not ' + init), True, True) != 'PASS'
assert classify('present', serial + b'Kernel panic - not syncing: init died\n', True, True) == 'FAIL'
assert classify('present', serial + start, True, True) == 'FAIL'
assert classify('present', panic, True, True) == 'FAIL'
assert classify('present', init + start + live, True, True) == 'FAIL'
assert classify('present', serial.replace(b'6.18.71', b'6.18.711'), True, True) == 'FAIL'
print('PASS: 14 Rust PID 1 controls')

boot = runpy.run_path(str(Path(__file__).resolve().with_name('boot.py')))
assert boot['pair_matches']({'dev/console': 1}, {'dev/console': 1, 'init': 2})
assert not boot['pair_matches']({'dev/console': 1}, {'dev/console': 3, 'init': 2})
assert not boot['pair_matches']({}, {'init': 2, 'bin/sh': 3})
assert not boot['pair_matches']({}, {})
print('PASS: 4 archive comparison controls')
