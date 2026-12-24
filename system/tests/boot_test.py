import runpy
import struct
import zlib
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

def frame(lit):
    return b'P6\n1280 800\n255\n' + b'\xaa' * lit + bytes(1280 * 800 * 3 - lit)


assert boot['screen_has_text'](frame(60000))
assert not boot['screen_has_text'](frame(0))
assert not boot['screen_has_text'](frame(8 * 16 * 3))  # A lone cursor is not output.
assert not boot['screen_has_text'](frame(20000))  # Boot menu left behind.
assert not boot['screen_has_text'](b'')
print('PASS: 5 screen output controls')

logged = start + b'[    1.4] ASTITVA_INIT\r\n[    6.4] ASTITVA_ALIVE\r\n'
assert classify('noserial', boot['console_lines']('noserial', logged), True, True) == 'PASS'
assert classify('present', boot['console_lines']('present', logged), True, True) != 'PASS'
died = start + b'[    1.5] Kernel panic - not syncing: Attempted to kill init! exitcode=0x0000000b\r\n'
assert classify('noserial', boot['console_lines']('noserial', died), True, True) == 'FAIL'
print('PASS: 3 missing serial port controls')

def picture(pixels):
    return b'P6\n1280 800\n255\n' + boot['LIME'] * pixels + bytes((1280 * 800 - pixels) * 3)


assert boot['screen_has_brand'](picture(5000))
assert not boot['screen_has_brand'](picture(100))
assert not boot['screen_has_brand'](frame(60000))  # Kernel messages instead of the boot screen.
assert classify('splash', boot['console_lines']('splash', logged), True, True) == 'PASS'
assert classify('splash', boot['console_lines']('splash', died), True, True) == 'FAIL'
print('PASS: 5 boot screen controls')

decode = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'init/png.py'))['decode']


def png(kind, body, color=6):
    def chunk(name, data):
        return struct.pack('>I', len(data)) + name + data + bytes(4)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 2, 2, 8, color, 0, 0, 0)) +
            chunk(b'IDAT', zlib.compress(b'\0' + bytes(range(8)) + bytes([kind]) + body)))


ones, top = b'\1' * 8, bytes(range(8))
left = [1, 1, 1, 1, 2, 2, 2, 2]
want = {0: list(ones), 1: left, 2: [n + 1 for n in top], 3: [1, 1, 2, 2, 3, 4, 5, 5], 4: [1, 2, 3, 4, 5, 6, 7, 8]}
for kind, row in want.items():
    assert decode(png(kind, ones)) == top + bytes(row), kind
for bad in (b'', png(5, ones), png(0, ones[1:]), png(0, ones, color=3)):
    try:
        decode(bad)
    except ValueError:
        continue
    raise AssertionError('Accepted a bad PNG')
print('PASS: 9 PNG decoder controls')
