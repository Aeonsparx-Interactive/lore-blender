"""The Lore sidebar panel."""

from __future__ import annotations

import os

import bpy

from . import actions, blendiff_support, runtime
from .core.i18n import iface_
from .ui_utils import draw_wrapped_label, shorten_middle_ui


def _error_box(layout, context, heading: str, text: str) -> None:
    box = layout.box()
    box.alert = True
    draw_wrapped_label(box, context, heading, icon="ERROR", alert=True)
    if text:
        draw_wrapped_label(box, context, text, alert=True)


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
                context,
                iface_("Lore CLI is not available."),
                resolution.error or iface_("Set the Lore executable in Add-on Preferences."),
            )
            layout.operator("lore.open_preferences", icon="PREFERENCES")
            return

        if not file_path:
            box = layout.box()
            box.label(text=iface_("No saved .blend file"), icon="FILE_BLEND")
            draw_wrapped_label(
                box,
                context,
                iface_(
                    "Save the current scene inside a Lore workspace. The add-on manages "
                    "only the saved .blend file."
                ),
            )
            return

        bundle = runtime.current_bundle()
        busy = runtime.has_work()
        busy_label = runtime.busy_label()
        unsaved = bool(bpy.data.is_dirty)
        file_exists = os.path.isfile(file_path)

        header = layout.row()
        header.label(
            text=shorten_middle_ui(os.path.basename(file_path), context),
            icon="FILE_BLEND",
        )

        status_error = runtime.current_status_error()
        if bundle is None and status_error:
            _error_box(layout, context, iface_("Lore status is unavailable."), status_error)
        elif bundle is None and (runtime.status_is_loading() or busy):
            draw_wrapped_label(
                layout,
                context,
                iface_("Reading Lore status..."),
                icon="INFO",
            )
        elif bundle is None:
            draw_wrapped_label(
                layout,
                context,
                iface_("Waiting for Lore status..."),
                icon="INFO",
            )

        if bundle is not None:
            snapshot = bundle.snapshot
            repo = snapshot.repo
            file_status = snapshot.file

            info = layout.box()
            info.label(
                text=iface_("Branch: {branch}").format(
                    branch=repo.branch_name or iface_("(unknown)")
                )
            )
            if repo.revision_number == 0:
                info.label(text=iface_("Revision: no commits"))
            else:
                info.label(
                    text=iface_("Revision: #{number}  {hash}").format(
                        number=repo.revision_number,
                        hash=repo.revision_short,
                    )
                )

            if file_status is None:
                state_text = iface_("No local Lore changes")
            else:
                state_text = file_status.label()
            info.label(text=iface_("File: {state}").format(state=state_text), icon="INFO")

            if unsaved:
                row = info.row()
                row.alert = True
                row.label(text=iface_("Blender has unsaved changes"), icon="FILE_BLEND")

            if repo.pending_merge:
                row = info.row()
                row.alert = True
                row.label(text=iface_("A merge is pending"), icon="ERROR")

            if bundle.branch_error:
                _error_box(
                    layout,
                    context,
                    iface_("The local branch list could not be read."),
                    bundle.branch_error,
                )

            if (
                file_status is not None
                and file_status.is_new
                and not file_status.is_conflicted
            ):
                info.label(
                    text=iface_("New file: commit it to add it to Lore"),
                    icon="INFO",
                )

        if busy_label:
            progress = runtime.mutation_progress()
            if progress is not None:
                progress_row = layout.row()
                progress_row.progress(
                    factor=progress,
                    type="BAR",
                    text=f"{busy_label}...",
                )
            else:
                row = layout.row()
                row.label(text=f"{busy_label}...", icon="INFO")
            if runtime.can_cancel_mutation():
                cancel_row = layout.row()
                cancel_row.alert = True
                cancel_row.operator("lore.cancel_mutation", icon="CANCEL")

        notice = runtime.current_notice()
        if notice is not None:
            box = layout.box()
            if notice.is_error:
                box.alert = True
            icon = "ERROR" if notice.is_error else "CHECKMARK"
            draw_wrapped_label(
                box,
                context,
                notice.message,
                icon=icon,
                alert=notice.is_error,
            )
            if notice.detail:
                draw_wrapped_label(
                    box,
                    context,
                    notice.detail,
                    alert=notice.is_error,
                )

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
            draw_wrapped_label(layout, context, diff_avail.reason, icon="INFO")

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
                hints.append(
                    iface_("Commit or discard this file before switching branches.")
                )
            if (
                not branch_avail.allowed
                and not unsaved
                and bundle.snapshot.file is None
                and not bundle.branch_error
                and not bundle.snapshot.repo.pending_merge
            ):
                hints.append(iface_("There is no other local branch to switch to."))
            for hint in hints:
                draw_wrapped_label(layout, context, hint, icon="INFO")

        layout.separator()
        draw_wrapped_label(
            layout,
            context,
            iface_("Commits are local. Use Lore separately when you need to push."),
            icon="INFO",
        )


classes = (LORE_PT_main,)
