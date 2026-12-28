#!/usr/bin/env python3
"""Extract a single version's section from a Keep-a-Changelog file."""

import argparse
import re
import sys
from pathlib import Path

HEADING_RE = re.compile(r"^##\s+\[?(?P<version>[^\]\s]+)\]?(?:\s+-\s+.*)?$")


def extract_section(changelog: str, version: str) -> str:
    lines = changelog.splitlines()
    start = None
    found = []
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if not match:
            continue
        found_version = match.group("version")
        found.append(found_version)
        if found_version.lstrip("v") == version:
            start = index + 1
            break
    if start is None:
        raise ValueError(
            f"No changelog section found for version {version}. "
            f"Found: {', '.join(found) or 'none'}"
        )

    body = []
    for line in lines[start:]:
        if line.startswith("## "):
            break
        body.append(line)

    while body and (not body[-1].strip() or body[-1].strip() == "---"):
        body.pop()
    return "\n".join(body).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Version, e.g. 0.1.0")
    parser.add_argument(
        "--changelog", default="CHANGELOG.md", help="Path to CHANGELOG.md"
    )
    parser.add_argument("--output", help="Write notes to this file instead of stdout")
    args = parser.parse_args()

    try:
        section = extract_section(
            Path(args.changelog).read_text(encoding="utf-8"), args.version
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.output:
        Path(args.output).write_text(section, encoding="utf-8")
    else:
        sys.stdout.write(section)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
