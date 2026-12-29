"""Pure UI-action availability rules.

Keeping these decisions independent of Blender makes the button states easy to
reason about and to test.  The workflows still revalidate every condition when
an action actually runs.
"""

from __future__ import annotations

from dataclasses import dataclass

from .core.workflows import RefreshBundle


@dataclass(frozen=True)
class Availability:
    allowed: bool
    reason: str = ""


def _blocked(reason: str) -> Availability:
    return Availability(False, reason)


def _merge_in_progress(bundle: RefreshBundle) -> bool:
    return bundle.snapshot.repo.pending_merge


def commit_availability(
    bundle: RefreshBundle | None,
    *,
    unsaved: bool,
    file_exists: bool,
    busy: bool,
) -> Availability:
    if busy:
        return _blocked("A Lore operation is in progress.")
    if bundle is None:
        return _blocked("Lore status is not available yet.")
    if _merge_in_progress(bundle):
        return _blocked("Finish the pending merge with Lore first.")
    file = bundle.snapshot.file
    if file is not None and file.is_conflicted:
        return _blocked("Resolve this file's conflict with Lore first.")
    if not file_exists and not unsaved:
        return _blocked("The .blend is missing from disk.")
    if not unsaved and (file is None or not file.has_content_change):
        return _blocked("No changes to commit for this file.")
    return Availability(True)


def branch_availability(
    bundle: RefreshBundle | None,
    *,
    unsaved: bool,
    file_exists: bool,
    busy: bool,
) -> Availability:
    if busy:
        return _blocked("A Lore operation is in progress.")
    if bundle is None:
        return _blocked("Lore status is not available yet.")
    if bundle.branch_error:
        return _blocked("The local branch list could not be read.")
    if _merge_in_progress(bundle):
        return _blocked("Finish the pending merge with Lore first.")
    if unsaved:
        return _blocked("Save or discard Blender changes before switching branches.")
    if not file_exists:
        return _blocked("The .blend is missing from disk.")

    file = bundle.snapshot.file
    if file is not None and (
        file.staged or file.dirty or file.is_new or file.is_deleted or file.is_conflicted
    ):
        return _blocked("Commit or discard this file's Lore changes before switching branches.")
    if not any(not branch.is_current for branch in bundle.branches):
        return _blocked("There is no other local branch to switch to.")
    return Availability(True)


def discard_availability(
    bundle: RefreshBundle | None,
    *,
    unsaved: bool,
    busy: bool,
) -> Availability:
    if busy:
        return _blocked("A Lore operation is in progress.")
    if bundle is None:
        return _blocked("Lore status is not available yet.")
    if _merge_in_progress(bundle):
        return _blocked("Finish the pending merge with Lore first.")

    file = bundle.snapshot.file
    if file is not None:
        if file.is_conflicted:
            return _blocked("Resolve this file's conflict with Lore first.")
        if file.is_new:
            return _blocked("This file has no committed version to restore.")
        if file.has_content_change:
            return Availability(True)
    if unsaved:
        return Availability(True)
    return _blocked("No local changes to discard for this file.")


def diff_availability(
    bundle: RefreshBundle | None,
    *,
    busy: bool,
    blendiff_ready: bool,
    blendiff_message: str = "",
) -> Availability:
    """Whether the revision diff picker can run."""

    if not blendiff_ready:
        return _blocked(
            blendiff_message
            or "Revision diffing requires a supported BlenDiff add-on."
        )
    if busy:
        return _blocked("A Lore operation is in progress.")
    if bundle is None:
        return _blocked("Lore status is not available yet.")
    if bundle.revision_error:
        return _blocked(bundle.revision_error)
    if not bundle.revisions:
        return _blocked("This .blend has no committed Lore revisions to diff.")
    return Availability(True)


def sync_view_availability(
    bundle: RefreshBundle | None,
    *,
    unsaved: bool,
    file_exists: bool,
    busy: bool,
) -> Availability:
    if busy:
        return _blocked("A Lore operation is in progress.")
    if bundle is None:
        return _blocked("Lore status is not available yet.")
    if _merge_in_progress(bundle):
        return _blocked("Finish the pending merge with Lore first.")
    if unsaved:
        return _blocked("Save or discard Blender changes before syncing the view.")
    if not file_exists:
        return _blocked("The .blend is missing from disk.")

    file = bundle.snapshot.file
    if file is not None:
        if file.is_conflicted:
            return _blocked("Resolve this file's conflict with Lore first.")
        if file.staged or file.dirty or file.is_new or file.is_deleted:
            return _blocked("Commit or discard this file's Lore changes before syncing the view.")
    return Availability(True)
