"""The Lore sidebar panel."""

from __future__ import annotations

import os

import bpy

from . import actions, blendiff_support, runtime
from .ui_utils import shorten_middle, wrapped_lines


def _error_box(layout, heading: str, text: str, *, width: int = 42, max_lines: int = 6) -> None:
    box = layout.box()
    box.alert = True
    for index, line in enumerate(wrapped_lines(heading, width=width, max_lines=2)):
        row = box.row()
        row.alert = True
        row.label(text=line, icon="ERROR" if index == 0 else "NONE")
    for line in wrapped_lines(text, width=width, max_lines=max_lines):
        row = box.row()
        row.alert = True
        row.label(text=line)


class LORE_PT_main(bpy.types.Panel):
    bl_idname = "LORE_PT_main"
    bl_label = "Lore"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Lore"
    bl_order = 0

    def draw(self, context):
        layout = self.layout
        file_path = bpy.data.filepath
        resolution = runtime.get_resolution()

        if not resolution.ok:
            _error_box(
                layout,
                "Lore CLI is not available.",
                resolution.error or "Set the Lore executable in Add-on Preferences.",
                width=42,
            )
            layout.operator("lore.open_preferences", icon="PREFERENCES")
            return

        if not file_path:
            box = layout.box()
            box.label(text="No saved .blend file", icon="FILE_BLEND")
            for line in wrapped_lines(
                "Save the current scene inside a Lore workspace. The add-on manages only "
                "the saved .blend file.",
                width=42,
            ):
                box.label(text=line)
            return

        bundle = runtime.current_bundle()
        busy = runtime.has_work()
        busy_label = runtime.busy_label()
        unsaved = bool(bpy.data.is_dirty)
        file_exists = os.path.isfile(file_path)

        header = layout.row()
        header.label(text=shorten_middle(os.path.basename(file_path), 36), icon="FILE_BLEND")

        status_error = runtime.current_status_error()
        if bundle is None and status_error:
            _error_box(layout, "Lore status is unavailable.", status_error, width=42)
        elif bundle is None and (runtime.status_is_loading() or busy):
            layout.label(text="Reading Lore status...", icon="INFO")
        elif bundle is None:
            layout.label(text="Waiting for Lore status...", icon="INFO")

        if bundle is not None:
            snapshot = bundle.snapshot
            repo = snapshot.repo
            file_status = snapshot.file

            info = layout.box()
            info.label(text=f"Branch: {repo.branch_name or '(unknown)'}")
            if repo.revision_number == 0:
                info.label(text="Revision: no commits")
            else:
                info.label(text=f"Revision: #{repo.revision_number}  {repo.revision_short}")

            if file_status is None:
                state_text = "No local Lore changes"
            else:
                state_text = file_status.label()
            info.label(text=f"File: {state_text}", icon="INFO")

            if unsaved:
                row = info.row()
                row.alert = True
                row.label(text="Blender has unsaved changes", icon="FILE_BLEND")

            if repo.pending_merge:
                row = info.row()
                row.alert = True
                row.label(text="A merge is pending", icon="ERROR")

            if bundle.branch_error:
                _error_box(
                    layout,
                    "The local branch list could not be read.",
                    bundle.branch_error,
                    width=42,
                    max_lines=4,
                )

            if (
                file_status is not None
                and file_status.is_new
                and not file_status.is_conflicted
            ):
                info.label(text="New file: commit it to add it to Lore", icon="INFO")

        if busy_label:
            row = layout.row()
            row.label(text=f"{busy_label}...", icon="INFO")

        notice = runtime.current_notice()
        if notice is not None:
            box = layout.box()
            if notice.is_error:
                box.alert = True
            icon = "ERROR" if notice.is_error else "CHECKMARK"
            for index, line in enumerate(wrapped_lines(notice.message, width=42, max_lines=3)):
                row = box.row()
                if notice.is_error:
                    row.alert = True
                row.label(text=line, icon=icon if index == 0 else "NONE")
            if notice.detail:
                for line in wrapped_lines(notice.detail, width=42, max_lines=4):
                    row = box.row()
                    if notice.is_error:
                        row.alert = True
                    row.label(text=line)

        layout.separator()
        buttons_busy = busy
        support = blendiff_support.get_support()

        refresh_row = layout.row()
        refresh_row.enabled = not buttons_busy
        refresh_row.operator("lore.refresh", icon="FILE_REFRESH")

        if bundle is not None:
            commit_avail = actions.commit_availability(
                bundle,
                unsaved=unsaved,
                file_exists=file_exists,
                busy=buttons_busy,
            )
            branch_avail = actions.branch_availability(
                bundle,
                unsaved=unsaved,
                file_exists=file_exists,
                busy=buttons_busy,
            )
            discard_avail = actions.discard_availability(
                bundle,
                unsaved=unsaved,
                busy=buttons_busy,
            )
            sync_view_avail = actions.sync_view_availability(
                bundle,
                unsaved=unsaved,
                file_exists=file_exists,
                busy=buttons_busy,
            )
        else:
            commit_avail = actions.Availability(False)
            branch_avail = actions.Availability(False)
            discard_avail = actions.Availability(False)
            sync_view_avail = actions.Availability(False)

        diff_avail = actions.diff_availability(
            bundle,
            busy=buttons_busy,
            blendiff_ready=support.ready,
            blendiff_message=support.message,
        )

        sync_view_row = layout.row()
        sync_view_row.enabled = sync_view_avail.allowed
        sync_view_row.operator("lore.sync_view", icon="LINKED")

        branch_row = layout.row()
        branch_row.enabled = branch_avail.allowed
        branch_row.operator("lore.switch_branch", icon="INFO")

        commit_row = layout.row()
        commit_row.enabled = commit_avail.allowed
        commit_row.operator("lore.commit", icon="PLAY")

        discard_row = layout.row()
        discard_row.enabled = discard_avail.allowed
        discard_row.operator("lore.discard", icon="TRASH")

        layout.separator()
        diff_row = layout.row()
        diff_row.enabled = diff_avail.allowed
        diff_row.operator("lore.diff_revision", icon="TIME")

        if (
            not buttons_busy
            and not diff_avail.allowed
            and (not support.ready or bundle is not None)
        ):
            for line in wrapped_lines(diff_avail.reason, width=42, max_lines=3):
                layout.label(text=line, icon="INFO")

        if bundle is not None and not busy:
            hints: list[str] = []
            if (
                not branch_avail.allowed
                and not unsaved
                and not bundle.snapshot.repo.pending_merge
                and not bundle.branch_error
                and bundle.snapshot.file is not None
                and (
                    bundle.snapshot.file.staged
                    or bundle.snapshot.file.dirty
                    or bundle.snapshot.file.is_new
                )
            ):
                hints.append("Commit or discard this file before switching branches.")
            if (
                not branch_avail.allowed
                and not unsaved
                and bundle.snapshot.file is None
                and not bundle.branch_error
                and not bundle.snapshot.repo.pending_merge
            ):
                hints.append("There is no other local branch to switch to.")
            for hint in hints:
                for line in wrapped_lines(hint, width=42, max_lines=2):
                    layout.label(text=line, icon="INFO")

        layout.separator()
        for line in wrapped_lines(
            "Commits are local. Use Lore separately when you need to push.",
            width=42,
        ):
            layout.label(text=line, icon="INFO")


classes = (LORE_PT_main,)
