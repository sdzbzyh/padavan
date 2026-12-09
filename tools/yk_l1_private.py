#!/usr/bin/env python3
"""Read only UCI wireless data from a backup; never execute/extract archive paths."""
import argparse
import json
import os
from pathlib import Path
import re
import shlex
import tarfile

DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / 'trunk/configs/boards/YOUKU/YK-L1/bridge-private.h'


def read_uplink(backup):
    with tarfile.open(backup, 'r:*') as archive:
        members = [m for m in archive.getmembers()
                   if m.name.lstrip('./') == 'etc/config/wireless' and m.isfile()]
        if len(members) != 1 or members[0].size > 65536:
            raise ValueError('Expected exactly one small regular etc/config/wireless file')
        text = archive.extractfile(members[0]).read().decode('utf-8')
    sections = []
    section = None
    for line in text.splitlines():
        fields = shlex.split(line, comments=True)
        if not fields:
            continue
        if fields[0] == 'config':
            section = {'type': fields[1]}
            sections.append(section)
        elif fields[0] == 'option' and len(fields) == 3 and section is not None:
            section[fields[1]] = fields[2]
    stations = [s for s in sections if s['type'] == 'wifi-iface'
                and s.get('mode') == 'sta' and s.get('disabled', '0') != '1']
    if len(stations) != 1:
        raise ValueError('Expected exactly one enabled STA interface')
    sta = stations[0]
    if sta.get('encryption') not in ('psk2', 'psk2+ccmp', 'psk2+aes'):
        raise ValueError('Only WPA2-PSK/AES is supported by this profile')
    ssid, psk, bssid = (sta.get(k, '') for k in ('ssid', 'key', 'bssid'))
    # AP.dat is line-oriented: do not allow injected keys or list separators.
    if not 1 <= len(ssid.encode()) <= 32 or any(c in ssid + psk for c in '\r\n\0;'):
        raise ValueError('Invalid SSID or line/list separator in wireless parameters')
    if not (8 <= len(psk.encode()) <= 63 or re.fullmatch(r'[0-9a-fA-F]{64}', psk)):
        raise ValueError('Invalid WPA2 key length')
    if not re.fullmatch(r'(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}', bssid):
        raise ValueError('A fixed BSSID is required')
    octets = bytes.fromhex(bssid.replace(':', ''))
    if octets[0] & 1 or not any(octets):
        raise ValueError('BSSID must be nonzero unicast')
    return dict(SSID=ssid, PSK=psk, BSSID=bssid.upper())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup', type=Path)
    parser.add_argument('--output', type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    values = read_uplink(args.backup)
    content = '/* Local credentials: do not publish this header or the resulting image. */\n'
    for key, value in values.items():
        content += f'#define YKL1_UPLINK_{key} {json.dumps(value, ensure_ascii=False)}\n'
    args.output.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as out:
        out.write(content)
    os.chmod(args.output, 0o600)
    print('Private uplink header created; credentials omitted from output.')


if __name__ == '__main__':
    main()
