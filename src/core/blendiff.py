"""Pure helpers for the optional BlenDiff integration.

The add-on uses BlenDiff's Python modules when a supported BlenDiff add-on is
enabled in Blender.  Version checks and cache-file naming live here so they can
be tested without Blender.
"""

from __future__ import annotations

import os
import re
import uuid

#: BlenDiff versions this integration has been written against.  The private
#: module API used for snapshot capture and diffing is only known to match
#: within this range, so anything outside it disables revision diffing.
MIN_VERSION = (0, 9, 0)
MAX_VERSION_EXCLUSIVE = (0, 10, 0)
REQUIRED_VERSION_TEXT = ">=0.9.0,<0.10.0"

#: Extension used for the temporary revision file placed beside the working
#: .blend so Blender resolves its relative (//) library links.  The name is
#: meant to be listed in the repository's .loreignore (or .lore/ignore).
CACHE_EXTENSION = ".blendiffcache"

_VERSION_RE = re.compile(r"^[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:[-+].*)?$")


def parse_version(value: object) -> tuple[int, int, int] | None:
    """Parse a version string or tuple into a comparable triple."""

    if isinstance(value, (tuple, list)):
        if not 1 <= len(value) <= 3:
            return None
        try:
            parts = [int(part) for part in value]
        except (TypeError, ValueError):
            return None
        while len(parts) < 3:
            parts.append(0)
        return (parts[0], parts[1], parts[2])

    if not isinstance(value, str):
        return None
    match = _VERSION_RE.match(value.strip())
    if match is None:
        return None
    major = int(match.group(1))
    minor = int(match.group(2) or 0)
    patch = int(match.group(3) or 0)
    return (major, minor, patch)


def version_satisfies(value: object) -> bool:
    """Whether ``value`` falls inside the supported BlenDiff range."""

    parsed = parse_version(value)
    if parsed is None:
        return False
    return MIN_VERSION <= parsed < MAX_VERSION_EXCLUSIVE


def revision_cache_path(
    blend_file: str,
    revision: str,
    *,
    token: str | None = None,
) -> str:
    """Return a fresh path beside ``blend_file`` for a revision's .blend.

    ``lore file write`` refuses to overwrite an existing file, so callers pass
    a unique name and remove it after capturing the snapshot.
    """

    directory = os.path.dirname(os.path.abspath(blend_file))
    stem = os.path.splitext(os.path.basename(blend_file))[0] or "scene"
    short = "".join(ch for ch in str(revision or "")[:8] if ch.isalnum()) or "revision"
    suffix = token or uuid.uuid4().hex[:8]
    filename = f".{stem}.{short}.{suffix}{CACHE_EXTENSION}"
    return os.path.join(directory, filename)
