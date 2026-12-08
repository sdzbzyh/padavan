#!/usr/bin/env python3
"""Package only the already-inspected private image; never modifies a device."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tarfile

from yk_l1_image import inspect_image

EXPECTED_IMAGE = 'd673575f9e902401d9cd19aa3b0195d0f6a54dcd9f4a1d1f1205375d4fda7529'
OPENWRT_FIRMWARE_SIZE = 0x1FB0000
PADAVAN_STORAGE_OFFSET_IN_FIRMWARE = 0x1F70000


def make_payload(data):
    report = inspect_image(data)
    if report['sha256'] != EXPECTED_IMAGE:
        raise ValueError('This migration package is pinned to the inspected build only')
    # Write the ENTIRE existing firmware partition. FF padding clears old OpenWrt
    # overlay and the future Padavan Storage. It does not touch offsets below 0x50000.
    payload = data + b'\xff' * (OPENWRT_FIRMWARE_SIZE - len(data))
    assert set(payload[PADAVAN_STORAGE_OFFSET_IN_FIRMWARE:]) == {255}
    report['migration_payload_size'] = len(payload)
    report['migration_payload_sha256'] = hashlib.sha256(payload).hexdigest()
    report['storage_initialization'] = 'erased-ff within firmware partition'
    return payload, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    payload, report = make_payload(args.image.read_bytes())
    root = Path(__file__).resolve().parents[1]
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / 'YK-L1-migration.bin').write_bytes(payload)
    script = (root / 'tools/yk-l1-migrate.sh').read_text()
    assert script.count('@PAYLOAD_SHA256@') == 1
    script = script.replace('@PAYLOAD_SHA256@', report['migration_payload_sha256'])
    (args.output / 'migrate.sh').write_text(script)
    (args.output / 'manifest.json').write_text(json.dumps(report, indent=2) + '\n')
    shutil.copyfile(root / 'docs/yk-l1-migration.md', args.output / 'README.md')
    hashes = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ' + p.name + '\n'
                     for p in sorted(args.output.iterdir()))
    (args.output / 'SHA256SUMS').write_text(hashes)
    archive = args.output.parent / 'yk-l1-one-time-migration.tar.gz'
    with tarfile.open(archive, 'w:gz') as tar:
        tar.add(args.output, arcname='yk-l1-one-time-migration')
    print('::notice title=YK-L1 migration bundle::' + json.dumps(report, separators=(',', ':')))


if __name__ == '__main__':
    main()
