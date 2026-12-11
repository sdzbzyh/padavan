#!/usr/bin/env python3
"""Extract actionable errors, not OpenSSL's decorative *** banner, from CI logs."""
import argparse
import re
import zipfile

ERROR = re.compile(r'\berror:|fatal error:|undefined reference|collect2:|No rule to make target|No such file or directory|Permission denied|Killed signal|No space left|Can.t locate', re.I)
MAKE = re.compile(r'make(?:\[\d+\])?: \*\*\*')
ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')


def extract(lines):
    clean = []
    for line in lines:
        line = ANSI.sub('', line).strip()
        line = re.sub(r'^\d{4}-\d\d-\d\dT\S+\s+', '', line)
        line = re.sub(r'^##\[error\]', '', line)
        if line.startswith(('echo ', 'print(', 'errors =', 'for line ', 'if [', 'python3 ')):
            continue
        clean.append(line)
    primary = list(dict.fromkeys(line for line in clean if ERROR.search(line)))
    secondary = list(dict.fromkeys(line for line in clean if MAKE.search(line)))
    return primary[:25] + secondary[-10:]


def annotate(lines):
    for line in extract(lines):
        # Only diagnostic lines, not compiler source-context/credential lines.
        line = line.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
        print('::error title=Target build diagnostic::' + line)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path')
    args = parser.parse_args()
    if zipfile.is_zipfile(args.path):
        with zipfile.ZipFile(args.path) as archive:
            lines = []
            for name in archive.namelist():
                if name.endswith('.txt'):
                    lines.extend(archive.read(name).decode(errors='replace').splitlines())
    else:
        with open(args.path, errors='replace') as stream:
            lines = stream.read().splitlines()
    annotate(lines)


if __name__ == '__main__':
    main()
