"""Lore workflows for the current Blender file.

These functions are deliberately ``bpy``-free and are executed on worker
threads.  They never use destructive Lore flags and never operate on paths
other than the current ``.blend``.
"""

from __future__ import annotations

import os
import tempfile
import threading
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from . import cli, models, views
from .errors import LoreError
from .i18n import iface_
from .models import BranchEntry, FileStatus, RepoInfo, RepositorySnapshot, RevisionEntry


def status_action() -> str:
    return iface_("Reading Lore status")


def stage_action() -> str:
    return iface_("Staging the current file")


def commit_action() -> str:
    return iface_("Committing the current file")


def switch_action() -> str:
    return iface_("Switching branches")


def discard_action() -> str:
    return iface_("Restoring the file from Lore")


def view_action() -> str:
    return iface_("Synchronizing the Lore view")


def history_action() -> str:
    return iface_("Reading the file's revisions")


def extract_action() -> str:
    return iface_("Reading the selected revision")

#: How many file revisions the picker offers.  Enough to cover recent work
#: without making the dropdown unwieldy.
REVISION_HISTORY_LIMIT = 30


@dataclass(frozen=True)
class RefreshBundle:
    snapshot: RepositorySnapshot
    branches: tuple[BranchEntry, ...]
    branch_error: str | None = None
    revisions: tuple[RevisionEntry, ...] = ()
    revision_error: str | None = None


@dataclass(frozen=True)
class CommitOutcome:
    branch_name: str
    revision: str
    revision_number: int
    message: str


@dataclass(frozen=True)
class SwitchOutcome:
    branch_name: str


@dataclass(frozen=True)
class DiscardOutcome:
    had_local_changes: bool
    was_staged: bool
    reset_ran: bool


@dataclass(frozen=True)
class SyncViewOutcome:
    added_rules: tuple[str, ...]
    revision_number: int
    synced_paths: tuple[str, ...] = ()
    synced_directories: tuple[str, ...] = ()


def _working_directory(blend_file: str) -> str:
    directory = os.path.dirname(os.path.abspath(blend_file))
    if not os.path.isdir(directory):
        raise LoreError(iface_("The folder containing the current .blend no longer exists."))
    return directory


def _relative_path(blend_file: str) -> str | None:
    return models.relative_path_for_file(blend_file)


def _require_repo_root(blend_file: str) -> str:
    root = models.find_repo_root(blend_file)
    if root is None:
        raise LoreError(
            iface_("Could not find the Lore workspace for the current file."),
            iface_("The file must live under a directory containing a .lore folder."),
        )
    return os.fspath(root)


def _require_relative_path(blend_file: str) -> str:
    relative = _relative_path(blend_file)
    if relative is None:
        raise LoreError(
            iface_("Could not find the Lore workspace for the current file."),
            iface_("The file must live under a directory containing a .lore folder."),
        )
    return relative


def _run_status_for_file(
    executable: str,
    blend_file: str,
    *,
    scan: bool = True,
) -> tuple[RepoInfo, FileStatus | None]:
    args = ["status"]
    if scan:
        args.append("--scan")
    args.extend(["--", blend_file])
    result = cli.run_lore(
        executable,
        args,
        cwd=_working_directory(blend_file),
        local=True,
    )
    cli.raise_on_failure(result, status_action())
    relative = _relative_path(blend_file)
    snapshot = models.parse_snapshot(result.events, relative)
    return snapshot.repo, snapshot.file


def _run_full_status(executable: str, blend_file: str) -> tuple[RepoInfo, list[dict[str, Any]]]:
    result = cli.run_lore(
        executable,
        ["status"],
        cwd=_working_directory(blend_file),
        local=True,
    )
    cli.raise_on_failure(result, status_action())
    return models.parse_repository(result.events), list(result.events)


def refresh_status(
    executable: str,
    blend_file: str,
    *,
    include_revisions: bool = False,
) -> RefreshBundle:
    """Query local status for the file and the local branch list.

    ``status --scan`` persists Lore's dirty flags for this one file, which is
    what lets Blender-side edits show up in the UI.  It does not stage or
    modify the file's content.  ``include_revisions`` also lists the file's
    recent revisions for the diff picker; callers only ask for that when
    BlenDiff is available.
    """

    cwd = _working_directory(blend_file)
    args = ["status", "--scan", "--", blend_file]
    result = cli.run_lore(executable, args, cwd=cwd, local=True)
    cli.raise_on_failure(result, status_action())
    relative = _relative_path(blend_file)
    snapshot = models.parse_snapshot(result.events, relative)

    branches: tuple[BranchEntry, ...] = ()
    branch_error: str | None = None
    try:
        branch_result = cli.run_lore(
            executable,
            ["branch", "list"],
            cwd=cwd,
            local=True,
        )
        cli.raise_on_failure(
            branch_result,
            iface_("Reading the local branch list"),
        )
        branches = tuple(
            branch for branch in models.parse_branches(branch_result.events) if not branch.archived
        )
    except LoreError as exc:
        branch_error = exc.user_message()

    revisions: tuple[RevisionEntry, ...] = ()
    revision_error: str | None = None
    if include_revisions:
        try:
            revisions = list_file_revisions(executable, blend_file)
        except LoreError as exc:
            revision_error = exc.user_message()

    return RefreshBundle(
        snapshot=snapshot,
        branches=branches,
        branch_error=branch_error,
        revisions=revisions,
        revision_error=revision_error,
    )


def list_file_revisions(
    executable: str,
    blend_file: str,
    *,
    limit: int = REVISION_HISTORY_LIMIT,
) -> tuple[RevisionEntry, ...]:
    """List recent Lore revisions for the current ``.blend``.

    A file that has never been committed has no history; Lore reports that as
    a "file not found" error, which is presented as an empty list instead.
    """

    if limit <= 0:
        return ()
    cwd = _working_directory(blend_file)
    result = cli.run_lore(
        executable,
        ["file", "history", "--", blend_file, str(limit)],
        cwd=cwd,
        local=True,
    )
    if not result.successful:
        message = result.first_error_message().lower()
        if result.error_code() == 82 or "file not found" in message:
            return ()
        cli.raise_on_failure(result, history_action())
    # Lore treats LENGTH as a hop count and may include one extra revision;
    # cap the list so the picker shows at most ``limit`` entries.
    return tuple(models.parse_file_history(result.events))[:limit]


def write_revision_file(
    executable: str,
    blend_file: str,
    revision: str,
    output_path: str,
) -> None:
    """Write ``revision``'s copy of the current ``.blend`` to ``output_path``.

    The destination must be a fresh path: Lore refuses to overwrite existing
    files.  It is expected to sit beside the working copy so Blender can
    resolve the file's relative library links.
    """

    revision = (revision or "").strip()
    if not revision:
        raise LoreError(iface_("Choose a Lore revision to diff."))
    _require_relative_path(blend_file)
    cwd = _working_directory(blend_file)
    blend_path = os.path.abspath(blend_file)
    output_path = os.path.abspath(output_path)
    if os.path.exists(output_path):
        raise LoreError(
            iface_("The temporary revision file already exists."),
            output_path,
        )

    result = cli.run_lore(
        executable,
        [
            "file",
            "write",
            "--revision",
            revision,
            "--path",
            blend_path,
            "--output",
            output_path,
        ],
        cwd=cwd,
    )
    cli.raise_on_failure(result, extract_action())
    if not os.path.isfile(output_path):
        raise LoreError(
            iface_("Lore did not write the selected revision."),
            output_path,
        )


def _ensure_not_pending_merge(repo: RepoInfo, action: str) -> None:
    if repo.pending_merge:
        raise LoreError(
            iface_(
                "A merge is in progress. {action} is disabled until the merge is "
                "finished."
            ).format(action=iface_(action)),
            iface_("Use Lore to finish or abort the pending merge first."),
        )


def _ensure_not_conflicted(file: FileStatus | None, filename: str, action: str) -> None:
    if file is not None and file.is_conflicted:
        raise LoreError(
            iface_("{file} has an unresolved conflict.").format(file=filename),
            iface_("Resolve the conflict with Lore before {action}.").format(
                action=iface_(action)
            ),
        )


def _filename(blend_file: str) -> str:
    return os.path.basename(blend_file)


def commit_file(executable: str, blend_file: str, message: str) -> CommitOutcome:
    """Stage and commit only ``blend_file``.

    Lore commits the entire staged revision, so this function refuses to run
    when another path is staged.  It checks again after staging and rolls back
    only its own staging if another path appeared concurrently.
    """

    message = (message or "").strip()
    if not message:
        raise LoreError(iface_("Enter a commit message."))
    if not os.path.isfile(blend_file):
        raise LoreError(
            iface_("The current .blend is missing from disk."),
            iface_("Save the file again before committing it."),
        )

    relative = _require_relative_path(blend_file)
    filename = _filename(blend_file)
    cwd = _working_directory(blend_file)

    # Preflight before staging: the current file may already be staged, but
    # nothing else may be.
    repo, events = _run_full_status(executable, blend_file)
    _ensure_not_pending_merge(repo, iface_("Committing"))
    current = models.select_file_status(events, relative)
    _ensure_not_conflicted(current, filename, iface_("committing"))
    other_staged = models.staged_entries_elsewhere(events, relative)
    if other_staged:
        raise LoreError(
            iface_("Other files are already staged, and Lore commits every staged file."),
            iface_(
                "Stage or unstage them with Lore so that only this .blend is staged:\n"
                "{paths}"
            ).format(paths=models.format_staged_others(other_staged)),
        )

    # Read the file against the current revision before staging it.  This
    # catches a conflict or a file that disappeared between the save and now.
    repo, file_status = _run_status_for_file(executable, blend_file, scan=True)
    _ensure_not_pending_merge(repo, iface_("Committing"))
    _ensure_not_conflicted(file_status, filename, iface_("committing"))
    if file_status is not None and file_status.is_deleted and not os.path.isfile(blend_file):
        raise LoreError(
            iface_(
                "The current .blend is missing from disk. Save it again before "
                "committing."
            )
        )

    stage_result = cli.run_lore(
        executable,
        ["stage", "--", blend_file],
        cwd=cwd,
    )
    cli.raise_on_failure(stage_result, stage_action())

    # Verify immediately before commit.  A concurrent writer could have
    # staged another path; in that case only undo our own staging and abort.
    repo_after, events_after = _run_full_status(executable, blend_file)
    _ensure_not_pending_merge(repo_after, iface_("Committing"))
    other_staged = models.staged_entries_elsewhere(events_after, relative)
    current_staged = models.current_staged_entry(events_after, relative)
    if other_staged:
        rollback_note = _rollback_current_staging(executable, cwd, blend_file)
        raise LoreError(
            iface_("Another file became staged, so the commit was cancelled."),
            iface_("Only this .blend may be committed by this add-on.")
            + rollback_note
            + "\n"
            + iface_("Other staged paths:")
            + "\n"
            + models.format_staged_others(other_staged),
        )
    if current_staged is None:
        raise LoreError(
            iface_("No changes to commit for this file."),
            iface_("Lore found nothing new to stage for the .blend."),
        )

    commit_result = cli.run_lore(
        executable,
        ["commit", "--", message],
        cwd=cwd,
    )
    cli.raise_on_failure(commit_result, commit_action())

    revision = ""
    revision_number = 0
    for event in commit_result.events_named("revisionCommitRevision"):
        data = event.get("data")
        if isinstance(data, dict):
            revision = str(data.get("revision") or "")
            try:
                revision_number = int(data.get("revisionNumber") or 0)
            except (TypeError, ValueError):
                revision_number = 0

    return CommitOutcome(
        branch_name=repo_after.branch_name,
        revision=revision or repo_after.revision,
        revision_number=revision_number or repo_after.revision_number,
        message=message,
    )


def _rollback_current_staging(executable: str, cwd: str, blend_file: str) -> str:
    try:
        result = cli.run_lore(
            executable,
            ["file", "unstage", "--", blend_file],
            cwd=cwd,
        )
        cli.raise_on_failure(result, iface_("Undoing the current file's staging"))
        return "\n" + iface_("The current file was unstaged again.")
    except LoreError as exc:
        return "\n" + iface_("The current file could not be unstaged: {error}").format(
            error=exc.summary
        )


def switch_branch(executable: str, blend_file: str, branch_name: str) -> SwitchOutcome:
    """Switch the working tree to another locally listed branch."""

    branch_name = (branch_name or "").strip()
    if not branch_name:
        raise LoreError(iface_("Choose a branch to switch to."))
    if not os.path.isfile(blend_file):
        raise LoreError(
            iface_("The current .blend is missing from disk."),
            iface_("Restore the file before switching branches."),
        )

    cwd = _working_directory(blend_file)
    filename = _filename(blend_file)
    repo, file_status = _run_status_for_file(executable, blend_file, scan=True)
    _ensure_not_pending_merge(repo, iface_("Switching branches"))
    _ensure_not_conflicted(file_status, filename, iface_("switching branches"))
    if repo.branch_name == branch_name:
        raise LoreError(
            iface_("Already on branch {branch}.").format(branch=branch_name)
        )
    if file_status is not None and (
        file_status.staged
        or file_status.dirty
        or file_status.is_new
        or file_status.is_deleted
    ):
        raise LoreError(
            iface_("The current .blend has local Lore changes."),
            iface_(
                "Commit or discard them before switching branches, then reload and try "
                "again."
            ),
        )

    result = cli.run_lore(
        executable,
        ["branch", "switch", "--", branch_name],
        cwd=cwd,
    )
    cli.raise_on_failure(result, switch_action())
    target_name = branch_name
    for event in result.events_named("branchSwitchEnd"):
        data = event.get("data")
        if isinstance(data, dict):
            branch = data.get("branch")
            if isinstance(branch, dict) and branch.get("name"):
                target_name = str(branch["name"])
    return SwitchOutcome(branch_name=target_name)


def discard_file(executable: str, blend_file: str) -> DiscardOutcome:
    """Restore the current file from the checked-out revision.

    A staged change is unstaged first because Lore's file reset refuses staged
    state.  A file that is not present in the current revision (an addition)
    is never deleted: this addon only restores content that exists in depot.
    """

    cwd = _working_directory(blend_file)
    filename = _filename(blend_file)
    repo, file_status = _run_status_for_file(executable, blend_file, scan=True)
    _ensure_not_pending_merge(repo, iface_("Discarding local changes"))
    _ensure_not_conflicted(file_status, filename, iface_("discarding changes"))

    if file_status is None:
        return DiscardOutcome(had_local_changes=False, was_staged=False, reset_ran=False)

    if file_status.is_new:
        raise LoreError(
            iface_(
                "This file has no committed version in Lore, so there is nothing to "
                "restore."
            ),
            iface_(
                "The add-on will not delete a new or untracked file. Commit it first, "
                "or use Blender's own revert command for unsaved data."
            ),
        )

    was_staged = file_status.staged
    if was_staged:
        unstage_result = cli.run_lore(
            executable,
            ["file", "unstage", "--", blend_file],
            cwd=cwd,
        )
        cli.raise_on_failure(
            unstage_result,
            iface_("Unstaging the current file"),
        )

    reset_result = cli.run_lore(
        executable,
        ["file", "reset", "--", blend_file],
        cwd=cwd,
    )
    cli.raise_on_failure(reset_result, discard_action())
    return DiscardOutcome(
        had_local_changes=file_status.has_content_change or was_staged,
        was_staged=was_staged,
        reset_ran=True,
    )


def _sync_progress_fraction(event: dict[str, Any]) -> float | None:
    """Map one Lore sync event to an overall 0..1 progress fraction."""

    if event.get("tagName") != "revisionSyncProgress":
        return None
    data = event.get("data")
    if not isinstance(data, dict):
        return None
    try:
        files_done = int(data.get("fileUpdate") or 0) + int(data.get("fileDelete") or 0)
        files_total = int(data.get("fileUpdateTotal") or 0) + int(
            data.get("fileDeleteTotal") or 0
        )
    except (TypeError, ValueError):
        return None
    if files_total > 0:
        return min(max(files_done / files_total, 0.0), 1.0)
    try:
        bytes_done = float(data.get("bytesUpdate") or 0.0)
        bytes_total = float(data.get("bytesUpdateTotal") or 0.0)
    except (TypeError, ValueError):
        return None
    if bytes_total > 0:
        return min(max(bytes_done / bytes_total, 0.0), 1.0)
    return None


def _run_view_sync_pass(
    executable: str,
    cwd: str,
    lore_directory: str,
    view_content: str,
    *,
    on_event: Callable[[dict[str, Any]], None] | None,
    cancel_event: threading.Event | None = None,
) -> int:
    """Run one ``lore sync --view`` with a temporary view file.

    Returns the revision number reported by Lore (0 when absent) and always
    removes the temporary view file.
    """

    temp_path = ""
    try:
        try:
            handle = tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                prefix="lore-blender-view-",
                suffix=".view",
                dir=lore_directory,
                delete=False,
            )
        except OSError as exc:
            raise LoreError(
                iface_("The Lore view filter could not be written."),
                str(exc),
            ) from exc
        temp_path = handle.name
        try:
            handle.write(view_content)
        finally:
            handle.close()

        result = cli.run_lore(
            executable,
            ["sync", "--view", temp_path],
            cwd=cwd,
            on_event=on_event,
            cancel_event=cancel_event,
        )
        cli.raise_on_failure(result, view_action())
    finally:
        if temp_path:
            try:
                os.unlink(temp_path)
            except OSError:
                pass

    revision_number = 0
    for event in result.events_named("revisionSyncRevision"):
        data = event.get("data")
        if isinstance(data, dict):
            try:
                revision_number = int(data.get("revisionNumber") or 0)
            except (TypeError, ValueError):
                revision_number = 0
    return revision_number


def sync_view_for_libraries(
    executable: str,
    blend_file: str,
    missing_relative_paths: Sequence[str],
    *,
    on_progress: Callable[[float], None] | None = None,
    linked_libraries: Sequence[str] = (),
    cancel_event: threading.Event | None = None,
) -> SyncViewOutcome:
    """Add missing dependency paths to the instance view and sync them to disk.

    The instance's existing view is extended and Lore writes the resulting
    filter itself through ``lore sync --view``.  A workspace without a view
    filter is left untouched because it already materializes the whole
    repository.

    ``linked_libraries`` are the current file's raw relative (``//``) library
    references.  For each linked library in a repository subfolder, that
    folder is re-included as a whole (``!/folder/``); Lore then materializes
    the library together with the textures and other files kept beside it,
    without opening the library in a second Blender process.  A library that
    lives directly in the repository root cannot re-include the root without
    defeating the view filter, so a missing root-level library is added as an
    individual file rule.

    ``on_progress`` receives the overall sync completion as a fraction in
    ``0..1``, updated from Lore's ``revisionSyncProgress`` events while the
    sync is still running.  Setting ``cancel_event`` stops the Lore process and
    raises ``OperationCancelled``.
    """

    file_targets: list[str] = []
    seen_files: set[str] = set()
    for relative_path in missing_relative_paths:
        normalized = str(relative_path or "").replace("\\", "/").strip("/")
        if not normalized:
            continue
        key = models.path_key(normalized)
        if key in seen_files:
            continue
        seen_files.add(key)
        file_targets.append(normalized)
    if not file_targets and not linked_libraries:
        raise LoreError(iface_("No missing linked libraries to add to the Lore view."))

    root = _require_repo_root(blend_file)
    existing_view = views.read_instance_view(root)
    if existing_view is None:
        raise LoreError(
            iface_("This Lore workspace has no view filter."),
            iface_(
                "The whole repository is already materialized, so there is no view to "
                "update."
            ),
        )
    if not views.view_has_exclusions(existing_view):
        raise LoreError(
            iface_("The Lore view filter has no exclusions."),
            iface_(
                "A view that only re-includes paths has no effect; add an exclusion "
                "such as '/*' or '/path' to the view first."
            ),
        )

    directory_targets: list[str] = []
    seen_directories: set[str] = set()
    root_library_targets: list[str] = []
    for raw_reference in linked_libraries:
        absolute = views.resolve_relative_path(blend_file, str(raw_reference or ""))
        if absolute is None:
            continue
        relative = models.relative_to_root(absolute, root)
        if not relative:
            continue
        normalized = relative.replace("\\", "/").strip("/")
        if not normalized:
            continue
        parent = os.path.dirname(normalized)
        if parent:
            key = models.path_key(parent)
            if key not in seen_directories:
                seen_directories.add(key)
                directory_targets.append(parent)
        elif not os.path.exists(absolute):
            key = models.path_key(normalized)
            if key not in seen_files:
                seen_files.add(key)
                root_library_targets.append(normalized)

    expected_paths: list[str] = []
    expected_keys: set[str] = set()
    for relative_path in (*file_targets, *root_library_targets):
        key = models.path_key(relative_path)
        if key in expected_keys:
            continue
        expected_keys.add(key)
        expected_paths.append(relative_path)

    directory_keys = [models.path_key(directory) for directory in directory_targets]

    def covered_by_directory(relative_path: str) -> bool:
        key = models.path_key(relative_path)
        return any(key.startswith(directory + "/") for directory in directory_keys)

    rule_files = [
        relative_path
        for relative_path in expected_paths
        if not covered_by_directory(relative_path)
    ]
    update = views.updated_view_content(
        existing_view,
        rule_files,
        directory_paths=directory_targets,
    )
    if not update.added_rules and not expected_paths:
        return SyncViewOutcome(added_rules=(), revision_number=0)

    cwd = _working_directory(blend_file)
    lore_directory = os.path.join(root, ".lore")

    def handle_event(event: dict[str, Any]) -> None:
        if on_progress is None:
            return
        fraction = _sync_progress_fraction(event)
        if fraction is not None:
            on_progress(fraction)

    revision_number = _run_view_sync_pass(
        executable,
        cwd,
        lore_directory,
        update.content,
        on_event=handle_event if on_progress is not None else None,
        cancel_event=cancel_event,
    )
    if on_progress is not None:
        on_progress(1.0)

    return SyncViewOutcome(
        added_rules=update.added_rules,
        revision_number=revision_number,
        synced_paths=tuple(expected_paths),
        synced_directories=tuple(directory_targets),
    )


def current_relative_path(blend_file: str) -> str | None:
    """Expose the repository-relative path for UI labels and tests."""

    return models.relative_path_for_file(blend_file)
