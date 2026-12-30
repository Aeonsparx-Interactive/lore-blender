"""Lore view-filter helpers for missing Blender dependencies.

Lore's view filter (``.lore/view`` in the repository instance) decides which
paths are materialized in the working tree.  Blender stores relative links to
other ``.blend`` libraries and external files (textures, movie clips, sounds,
fonts, volumes, cache files) as ``//``-prefixed paths; a missing reference
whose repository-relative path is outside the view can be restored by adding a
re-inclusion rule for it and running ``lore sync --view <file>``.

Everything here is ``bpy``-free so path mapping and view merging can be tested
without Blender.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterable, Sequence

from . import models
from .errors import LoreError
from .i18n import iface_


def instance_view_path(repo_root: str | os.PathLike[str]) -> str:
    return os.path.join(os.fspath(repo_root), ".lore", "view")


def read_instance_view(repo_root: str | os.PathLike[str]) -> str | None:
    """Return the instance's current view filter text, or None if unset."""

    path = instance_view_path(repo_root)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        raise LoreError(
            iface_("The Lore view filter could not be read."),
            str(exc),
        ) from exc


def resolve_relative_path(base_file: str, relative_path: str) -> str | None:
    """Resolve one ``//``-relative reference against the file that stores it.

    Absolute paths, and anything not using Blender's ``//`` relative prefix,
    return None and are ignored by the caller.  Blender resolves ``//`` paths
    in a linked library relative to that library file, so ``base_file`` must be
    the ``.blend`` that contains the reference.
    """

    if not relative_path or not relative_path.startswith("//"):
        return None
    suffix = relative_path[2:].replace("\\", "/").strip()
    parts = [part for part in suffix.split("/") if part]
    if not parts:
        return None
    base_directory = os.path.dirname(os.path.abspath(base_file))
    return os.path.normpath(os.path.join(base_directory, *parts))


def _resolve_relative_link(blend_file: str, library_path: str) -> str | None:
    """Resolve one ``//``-relative library link to an absolute path."""

    return resolve_relative_path(blend_file, library_path)


def missing_relative_files(
    blend_file: str,
    file_paths: Iterable[str],
) -> tuple[str, ...]:
    """Return repository-relative paths for missing ``//``-relative references.

    Absolute paths are ignored, as are relative references that resolve
    outside the Lore workspace or whose file is already present on disk.
    Duplicates are collapsed using Lore's path comparison rules.
    """

    root = models.find_repo_root(blend_file)
    if root is None:
        return ()
    missing: list[str] = []
    seen: set[str] = set()
    for file_path in file_paths:
        absolute = resolve_relative_path(blend_file, str(file_path or ""))
        if absolute is None or os.path.exists(absolute):
            continue
        relative = models.relative_to_root(absolute, root)
        if not relative:
            continue
        key = models.path_key(relative)
        if key in seen:
            continue
        seen.add(key)
        missing.append(relative)
    return tuple(missing)


def missing_relative_libraries(
    blend_file: str,
    library_paths: Iterable[str],
) -> tuple[str, ...]:
    """Return repository-relative paths for missing ``//``-relative links."""

    return missing_relative_files(blend_file, library_paths)


def view_rule_for_path(relative_path: str) -> str:
    normalized = relative_path.replace("\\", "/").strip("/")
    return f"!/{normalized}"


def view_rule_for_directory(relative_directory: str) -> str:
    """Re-include a repository-relative directory and everything below it."""

    normalized = relative_directory.replace("\\", "/").strip("/")
    return f"!/{normalized}/"


def view_has_exclusions(text: str) -> bool:
    """Whether a view filter contains at least one exclusion rule."""

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if not line.startswith("!"):
            return True
    return False


@dataclass(frozen=True)
class ViewUpdate:
    content: str
    added_rules: tuple[str, ...]


def updated_view_content(
    existing_text: str,
    relative_paths: Sequence[str],
    *,
    directory_paths: Sequence[str] = (),
) -> ViewUpdate:
    """Append missing re-inclusion rules to an existing view filter."""

    existing_rules = {
        line.strip().casefold()
        for line in existing_text.splitlines()
        if line.strip()
    }
    added: list[str] = []
    for relative_path in relative_paths:
        normalized = relative_path.replace("\\", "/").strip("/")
        if not normalized:
            continue
        rule = view_rule_for_path(normalized)
        key = rule.casefold()
        if key in existing_rules:
            continue
        existing_rules.add(key)
        added.append(rule)
    for relative_directory in directory_paths:
        normalized = relative_directory.replace("\\", "/").strip("/")
        if not normalized:
            continue
        rule = view_rule_for_directory(normalized)
        key = rule.casefold()
        if key in existing_rules:
            continue
        existing_rules.add(key)
        added.append(rule)
    if not added:
        return ViewUpdate(content=existing_text, added_rules=())
    body = existing_text
    if body and not body.endswith("\n"):
        body += "\n"
    body += "\n".join(added) + "\n"
    return ViewUpdate(content=body, added_rules=tuple(added))


def paths_missing_on_disk(
    repo_root: str | os.PathLike[str],
    relative_paths: Sequence[str],
) -> tuple[str, ...]:
    root = os.fspath(repo_root)
    missing: list[str] = []
    for relative_path in relative_paths:
        absolute = os.path.join(root, *relative_path.replace("\\", "/").split("/"))
        if not os.path.exists(absolute):
            missing.append(relative_path)
    return tuple(missing)
