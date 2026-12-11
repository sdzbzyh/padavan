#!/usr/bin/env python3
"""Public metadata for a private image; never read the private uplink header."""
import argparse
import hashlib
import json
import os
from pathlib import Path

from yk_l1_image import inspect_image


def build_manifest(image, config, commit):
    report = inspect_image(image)
    # Match make's last assignment semantics, including override inputs.
    values = {}
    for line in config.decode().splitlines():
        if line.startswith('CONFIG_') and '=' in line:
            key, value = line.split('=', 1)
            values[key] = value.strip()
    if values.get('CONFIG_FIRMWARE_YKL1_BRIDGE') != 'y':
        raise ValueError('Expected the opt-in bridge profile')
    for key in ('ENABLE_IPV6', 'ENABLE_USB', 'INCLUDE_DROPBEAR'):
        if values.get('CONFIG_FIRMWARE_' + key) != 'y':
            raise ValueError('Missing required feature: ' + key)
    experimental = values.get('CONFIG_FIRMWARE_YKL1_AUTOCONNECT_EXPERIMENTAL') == 'y'
    recovery = values.get('CONFIG_FIRMWARE_YKL1_RECOVERY') == 'y'
    if experimental and recovery:
        raise ValueError('Recovery cannot share the legacy auto-connect path')
    report.update(commit=commit, config_sha256=hashlib.sha256(config).hexdigest(),
                  profile='recovery' if recovery else ('experimental' if experimental else 'stable'),
                  disconnect_recovery=recovery,
                  autoconnect_policy='nvram-opt-in' if experimental else 'runtime-disabled',
                  contains_private_credentials=True,
                  runtime_validated=False)
    return report


def verify_recovery_root(root):
    applet = root / 'sbin/ykl1_recover'
    if not applet.is_symlink() or os.readlink(applet) != 'rc':
        raise ValueError('Recovery applet symlink is missing or incorrect')
    binary = (root / 'sbin/rc').read_bytes()
    if (len(binary) < 20 or binary[:6] != b'\x7fELF\x01\x01' or
            int.from_bytes(binary[18:20], 'little') != 8):
        raise ValueError('rc is not a 32-bit little-endian MIPS ELF')
    for marker in (b'YK-L1 recovery\0', b'scan-query-failed\0', b'startup-grace\0'):
        if marker not in binary:
            raise ValueError('Recovery backend was not linked into rc')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('config', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--rootfs', type=Path)
    args = parser.parse_args()
    report = build_manifest(args.image.read_bytes(), args.config.read_bytes(), os.environ.get('GITHUB_SHA', 'unknown'))
    if report['disconnect_recovery']:
        if args.rootfs is None:
            raise ValueError('Recovery builds require a final rootfs applet check')
        report['recovery_applet_verified'] = verify_recovery_root(args.rootfs)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
