#!/usr/bin/env python3
"""Inspect an Actions-built private image and prepare a NON-INSTALLING review bundle."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

from yk_l1_image import inspect_image
from yk_l1_private import read_uplink


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('backup', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    report = inspect_image(args.image.read_bytes())
    # Extract just the shared library to memory; never extract untrusted paths.
    library = subprocess.run(['unsquashfs', '-cat', '-o', str(report['kernel_end']),
                              str(args.image), 'lib/libshared.so'],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True).stdout
    uplink = read_uplink(args.backup)
    if not all(value.encode('utf-8') + b'\0' in library for value in uplink.values()):
        raise ValueError('The shared library does not contain the requested baked uplink')
    if b'192.168.6.2\0' not in library:
        raise ValueError('Expected management address not present')
    report['baked_uplink_present'] = True
    report['management_address_present'] = True
    report['note'] = 'String presence checks do not prove runtime NVRAM or DHCP/IPv6 behavior'
    args.output.mkdir(parents=True, exist_ok=True)
    image = args.output / 'YK-L1-private.trx'
    shutil.copyfile(args.image, image)
    (args.output / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    root = Path(__file__).resolve().parents[1]
    shutil.copyfile(root / 'tools/yk-l1-preflight.sh', args.output / 'preflight.sh')
    (args.output / 'README.txt').write_text('''YK-L1 private firmware inspection bundle — NOT a sysupgrade package.
Contains Wi-Fi credentials. Do not redistribute.

CRC, size, product, SquashFS and baked uplink checks passed on the build runner.
No hardware test or automatic rollback is available.
Do not upload this archive or the .trx to LuCI firmware upgrade.
Do not run sysupgrade -F or mtd write based on these checks alone.

On OpenWrt, the only supplied operation is READ-ONLY:
  sh preflight.sh YK-L1-private.trx SHA256_FROM_manifest.json
It checks board/partition geometry and SHA256. It does not erase/write/reboot.

Migration is not yet approved: bootloader compatibility, configuration initialization,
and recovery after loss of the downstream PC's DHCP connectivity remain unverified.
''')
    hashes = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                     for p in sorted(args.output.iterdir()) if p.is_file())
    (args.output / 'SHA256SUMS').write_text(hashes)
    archive = args.output.parent / 'yk-l1-inspected-private.tar.gz'
    with tarfile.open(archive, 'w:gz') as tar:
        tar.add(args.output, arcname='yk-l1-inspected-private')
    # A notice is also available via the GitHub Checks API; no private strings.
    print('::notice title=YK-L1 image inspection::' + json.dumps(report, separators=(',', ':')))


if __name__ == '__main__':
    main()
