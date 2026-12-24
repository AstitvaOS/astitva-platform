"""Check the resolved Linux configuration, independent of the build fragments."""
import sys
from pathlib import Path

BUILTINS = '''
BLK_DEV_INITRD BINFMT_ELF TTY PRINTK DEVTMPFS PROC_FS SYSFS TMPFS
USB USB_XHCI_HCD USB_XHCI_PCI USB_STORAGE USB_UAS SCSI BLK_DEV_SD
PARTITION_ADVANCED EFI_PARTITION FAT_FS VFAT_FS EXFAT_FS NLS_CODEPAGE_437
NLS_ISO8859_1 NLS_UTF8 INPUT HID HID_GENERIC USB_HID X86_64 ACPI PCI EFI
EFI_STUB SERIAL_8250 SERIAL_8250_CONSOLE
VT VT_CONSOLE DRM DRM_SIMPLEDRM DRM_FBDEV_EMULATION SYSFB_SIMPLEFB FB
FRAMEBUFFER_CONSOLE
'''.split()
REQUIRED = {f'CONFIG_{name}=y' for name in BUILTINS} | {
    'CONFIG_INITRAMFS_SOURCE=""', '# CONFIG_CMDLINE_BOOL is not set',
}


def errors(lines):
    missing = REQUIRED.difference(lines)
    if 'CONFIG_CMDLINE_OVERRIDE=y' in lines:
        missing.add('CONFIG_CMDLINE_OVERRIDE must be disabled')
    return sorted(missing)


def self_test():
    assert not errors(REQUIRED)
    for setting in REQUIRED:
        key = setting.removeprefix('# ').split('=')[0].split()[0]
        for replacement in ('', key + '=m', '# ' + key + ' is not set', key + '=y'):
            if replacement != setting:
                assert errors((REQUIRED - {setting}) | {replacement}) == [setting]
    assert errors(REQUIRED | {'CONFIG_CMDLINE_OVERRIDE=y'})


if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('Usage: config.py CONFIG|--self-test')
    if sys.argv[1] == '--self-test':
        self_test()
    else:
        problems = errors(Path(sys.argv[1]).read_text().splitlines())
        if problems:
            sys.exit('Boot configuration mismatch:\n' + '\n'.join(problems))
    print(f'PASS: {len(BUILTINS)} built-ins and boot command line/initramfs policy')
