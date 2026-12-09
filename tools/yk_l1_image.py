#!/usr/bin/env python3
"""Validate this tree's YK-L1 uImage-style .trx (not a sysupgrade compatibility claim)."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib

MAX_SIZE = 0x1F70000


def inspect_image(data):
    if not 500000 <= len(data) <= MAX_SIZE:
        raise ValueError('Image size outside YK-L1 Firmware bounds')
    magic, hcrc, timestamp, size, load, entry, dcrc = struct.unpack_from('>7I', data)
    if magic != 0x27051956:
        raise ValueError('Not a legacy uImage header')
    header = bytearray(data[:64])
    header[4:8] = b'\0' * 4
    if zlib.crc32(header) != hcrc:
        raise ValueError('Header CRC mismatch')
    if size != len(data) - 64 or zlib.crc32(data[64:]) != dcrc:
        raise ValueError('Payload size or CRC mismatch')
    if data[28:32] != bytes([5, 5, 2, 3]):
        raise ValueError('Expected Linux/MIPS/kernel/LZMA')
    if data[36:59].split(b'\0', 1)[0] != b'YK-L1':
        raise ValueError('Product ID is not YK-L1')
    kernel_end, = struct.unpack_from('>I', data, 60)
    if not 64 < kernel_end <= len(data) - 96:
        raise ValueError('Invalid Padavan kernel/rootfs boundary')
    if data[kernel_end:kernel_end + 4] != b'hsqs':
        raise ValueError('SquashFS not found at the declared kernel boundary')
    if struct.unpack_from('<H', data, kernel_end + 28)[0] != 4:
        raise ValueError('Expected SquashFS version 4')
    rootfs_size, = struct.unpack_from('<Q', data, kernel_end + 40)
    if not 96 <= rootfs_size <= len(data) - kernel_end:
        raise ValueError('SquashFS extends outside the image')
    if not all(0x80000000 <= addr < 0xA0000000 and addr % 4 == 0 for addr in (load, entry)):
        raise ValueError('Unexpected MIPS load/entry address')
    return dict(product='YK-L1', format='padavan-uimage', size=len(data),
                sha256=hashlib.sha256(data).hexdigest(), kernel_end=kernel_end,
                rootfs_bytes_used=rootfs_size, load=hex(load), entry=hex(entry),
                header_crc_valid=True, payload_crc_valid=True,
                hardware_tested=False, openwrt_sysupgrade_compatible=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', type=Path)
    parser.add_argument('--manifest', type=Path)
    args = parser.parse_args()
    result = inspect_image(args.image.read_bytes())
    text = json.dumps(result, indent=2) + '\n'
    if args.manifest:
        args.manifest.write_text(text)
    print(text, end='')


if __name__ == '__main__':
    main()
