"""Parsed Lore events and path helpers shared by workflows and UI."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

from .errors import LoreError
from .i18n import iface_

ZERO_HASH = "0" * 64


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return False


def _text(value: Any, default: str = "") -> str:
    if value is None:
        return default
    return str(value)


def _int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _is_zero_hash(value: str) -> bool:
    return not value or value == ZERO_HASH


def path_key(path: str) -> str:
    """Key used to compare repository-relative event paths."""

    normalized = path.replace("\\", "/").strip("/")
    return normalized.casefold() if os.name == "nt" else normalized


def _path_parts(path: str) -> list[str]:
    return [part for part in path.replace("\\", "/").split("/") if part]


@dataclass(frozen=True)
class RepoInfo:
    """Revision and branch information from ``repositoryStatusRevision``."""

    repository_id: str
    branch_id: str
    branch_name: str
    revision: str
    revision_number: int
    revision_staged: str
    revision_merged: str

    @property
    def revision_short(self) -> str:
        if _is_zero_hash(self.revision):
            return iface_("no commits")
        return self.revision[:8]

    @property
    def pending_merge(self) -> bool:
        return not _is_zero_hash(self.revision_merged)


@dataclass(frozen=True)
class FileStatus:
    """Lore's state for the one working-tree file the addon manages."""

    path: str
    action: str
    node_type: str
    size: int
    staged: bool
    dirty: bool
    merged: bool
    conflict: bool
    conflict_unresolved: bool
    conflict_mine: bool
    conflict_theirs: bool
    from_path: str = ""

    @property
    def is_directory(self) -> bool:
        return self.node_type == "directory"

    @property
    def is_new(self) -> bool:
        """The current revision does not hold this path yet."""

        return self.action == "add"

    @property
    def is_deleted(self) -> bool:
        return self.action == "delete"

    @property
    def is_conflicted(self) -> bool:
        return self.conflict or self.conflict_unresolved

    @property
    def has_content_change(self) -> bool:
        return self.staged or self.dirty or self.is_conflicted

    def label(self) -> str:
        if self.is_conflicted:
            return iface_("Conflict")

        if self.action == "add":
            if self.staged and self.dirty:
                return iface_("Staged new file + newer edits")
            if self.staged:
                return iface_("Staged new file")
            return iface_("New (not in depot)")

        if self.action == "delete":
            if self.staged and self.dirty:
                return iface_("Staged deletion + missing file")
            if self.staged:
                return iface_("Staged deletion")
            return iface_("Deleted from disk")

        if self.staged and self.dirty:
            return iface_("Staged + newer edits")
        if self.staged:
            return iface_("Staged for commit")
        if self.dirty:
            if self.action == "move":
                return iface_("Moved here")
            if self.action == "copy":
                return iface_("Copied here")
            return iface_("Modified")
        return iface_("No local Lore changes")


@dataclass(frozen=True)
class BranchEntry:
    branch_id: str
    name: str
    is_current: bool
    archived: bool
    latest: str


@dataclass(frozen=True)
class RevisionEntry:
    """One revision from ``lore file history``."""

    revision: str
    revision_number: int
    message: str = ""
    action: str = ""
    timestamp_ms: int = 0
    size: int = 0

    @property
    def short(self) -> str:
        return self.revision[:8] if self.revision else ""

    def label(self) -> str:
        message = self.message.strip() or self.action or iface_("(no message)")
        return iface_("#{number}  {short}  {message}").format(
            number=self.revision_number,
            short=self.short,
            message=message,
        )


@dataclass(frozen=True)
class RepositorySnapshot:
    repo: RepoInfo
    file: FileStatus | None


def parse_repository(events: Iterable[dict[str, Any]]) -> RepoInfo:
    revision_event: dict[str, Any] | None = None
    for event in events:
        if event.get("tagName") == "repositoryStatusRevision":
            revision_event = event
    if revision_event is None:
        raise LoreError(iface_("Lore returned no repository status."))

    data = revision_event.get("data")
    if not isinstance(data, dict):
        raise LoreError(iface_("Lore returned malformed repository status."))

    return RepoInfo(
        repository_id=_text(data.get("repository")),
        branch_id=_text(data.get("branch")),
        branch_name=_text(data.get("branchName")),
        revision=_text(data.get("revision")),
        revision_number=_int(data.get("revisionNumber")),
        revision_staged=_text(data.get("revisionStaged")),
        revision_merged=_text(data.get("revisionMerged")),
    )


def parse_file_status(data: dict[str, Any]) -> FileStatus:
    return FileStatus(
        path=_text(data.get("path")),
        action=_text(data.get("action")).lower(),
        node_type=_text(data.get("type")).lower(),
        size=_int(data.get("size")),
        staged=_truthy(data.get("flagStaged")),
        dirty=_truthy(data.get("flagDirty")),
        merged=_truthy(data.get("flagMerged")),
        conflict=_truthy(data.get("flagConflict")),
        conflict_unresolved=_truthy(data.get("flagConflictUnresolved")),
        conflict_mine=_truthy(data.get("flagConflictMine")),
        conflict_theirs=_truthy(data.get("flagConflictTheirs")),
        from_path=_text(data.get("fromPath")),
    )


def all_status_files(events: Iterable[dict[str, Any]]) -> list[FileStatus]:
    files: list[FileStatus] = []
    for event in events:
        if event.get("tagName") != "repositoryStatusFile":
            continue
        data = event.get("data")
        if isinstance(data, dict):
            files.append(parse_file_status(data))
    return files


def select_file_status(
    events: Iterable[dict[str, Any]],
    expected_relative_path: str | None = None,
) -> FileStatus | None:
    """Pick the file event belonging to the current .blend.

    Directory events can accompany a path-filtered status call, so they are
    ignored.  With a known repository-relative path we require an exact match;
    the single-non-directory fallback covers virtual instances where a
    ``.lore`` directory cannot be found from the filesystem.
    """

    files = [status for status in all_status_files(events) if not status.is_directory]
    if expected_relative_path:
        expected = path_key(expected_relative_path)
        exact = [status for status in files if path_key(status.path) == expected]
        if exact:
            return exact[0]
    if len(files) == 1:
        return files[0]
    return None


def parse_snapshot(
    events: Iterable[dict[str, Any]],
    expected_relative_path: str | None = None,
) -> RepositorySnapshot:
    events = list(events)
    return RepositorySnapshot(
        repo=parse_repository(events),
        file=select_file_status(events, expected_relative_path),
    )


def parse_branches(events: Iterable[dict[str, Any]]) -> list[BranchEntry]:
    branches: list[BranchEntry] = []
    for event in events:
        if event.get("tagName") != "branchListEntry":
            continue
        data = event.get("data")
        if not isinstance(data, dict):
            continue
        name = _text(data.get("name"))
        if not name:
            continue
        branches.append(
            BranchEntry(
                branch_id=_text(data.get("id")),
                name=name,
                is_current=_truthy(data.get("isCurrent")),
                archived=_truthy(data.get("archived")),
                latest=_text(data.get("latest")),
            )
        )
    return branches


def _metadata_value(event: dict[str, Any]) -> Any:
    data = event.get("data")
    if not isinstance(data, dict):
        return None
    value = data.get("value")
    if isinstance(value, dict):
        return value.get("data")
    return value


def parse_file_history(events: Iterable[dict[str, Any]]) -> list[RevisionEntry]:
    """Parse ``lore file history`` events into revision entries.

    Each ``fileHistory`` event is followed by ``metadata`` events carrying the
    commit message and timestamp, so the parser pairs them in stream order.
    """

    collected: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for event in events:
        tag = event.get("tagName")
        if tag == "fileHistory":
            data = event.get("data")
            if not isinstance(data, dict):
                current = None
                continue
            current = {
                "revision": _text(data.get("revision")),
                "revision_number": _int(data.get("revisionNumber")),
                "message": "",
                "action": _text(data.get("action")),
                "timestamp_ms": 0,
                "size": _int(data.get("size")),
            }
            collected.append(current)
        elif tag == "metadata" and current is not None:
            data = event.get("data")
            if not isinstance(data, dict):
                continue
            key = _text(data.get("key"))
            value = _metadata_value(event)
            if key == "message":
                current["message"] = _text(value)
            elif key == "timestamp":
                current["timestamp_ms"] = _int(value)

    revisions: list[RevisionEntry] = []
    for item in collected:
        if not item["revision"] or item["revision_number"] <= 0:
            continue
        revisions.append(RevisionEntry(**item))
    return revisions


def find_repo_root(file_path: str) -> Path | None:
    """Find the nearest ancestor holding Lore's ``.lore`` directory."""

    candidate = Path(os.path.abspath(file_path))
    for directory in candidate.parents:
        if (directory / ".lore").is_dir():
            return directory
    return None


def relative_to_root(file_path: str, root: Path | str) -> str | None:
    """Return a forward-slash repository-relative path, or None if outside."""

    root_path = Path(root)
    file_absolute = Path(os.path.abspath(file_path))
    try:
        relative = os.path.relpath(file_absolute, root_path)
    except ValueError:
        return None
    if relative == os.pardir or relative.startswith(os.pardir + os.sep):
        return None
    if relative == ".":
        return ""
    return relative.replace("\\", "/")


def relative_path_for_file(file_path: str) -> str | None:
    root = find_repo_root(file_path)
    if root is None:
        return None
    return relative_to_root(file_path, root)


def _is_ancestor_directory(event: FileStatus, current_relative: str) -> bool:
    if not event.is_directory:
        return False
    directory_parts = _path_parts(event.path)
    file_parts = _path_parts(current_relative)
    if not directory_parts or len(directory_parts) > len(file_parts):
        return False
    compare_directory = (
        [part.casefold() for part in directory_parts]
        if os.name == "nt"
        else directory_parts
    )
    compare_file = (
        [part.casefold() for part in file_parts]
        if os.name == "nt"
        else file_parts
    )
    return compare_directory == compare_file[: len(compare_directory)]


def _is_current_file_entry(event: FileStatus, current_relative: str) -> bool:
    return not event.is_directory and path_key(event.path) == path_key(current_relative)


def staged_entries_elsewhere(
    events: Iterable[dict[str, Any]],
    current_relative_path: str,
) -> list[FileStatus]:
    """Return staged changes that committing the current file would also commit.

    Directory events belonging to the current file's own path are excluded.
    A staged move or copy whose source is another path is considered a
    separate change even when its destination is the current file.
    """

    result: list[FileStatus] = []
    for status in all_status_files(events):
        if not status.staged:
            continue
        if _is_current_file_entry(status, current_relative_path):
            if status.action in {"move", "copy"} and status.from_path:
                if path_key(status.from_path) != path_key(current_relative_path):
                    result.append(status)
            continue
        if _is_ancestor_directory(status, current_relative_path):
            continue
        result.append(status)
    return result


def current_staged_entry(
    events: Iterable[dict[str, Any]],
    current_relative_path: str,
) -> FileStatus | None:
    for status in all_status_files(events):
        if (
            status.staged
            and _is_current_file_entry(status, current_relative_path)
            and not status.is_conflicted
        ):
            return status
    return None


def format_staged_others(entries: Sequence[FileStatus], limit: int = 3) -> str:
    lines = [entry.path for entry in entries[:limit]]
    if len(entries) > limit:
        lines.append(
            iface_("... and {count} more").format(count=len(entries) - limit)
        )
    return "\n".join(lines)
