"""Operators: the UI entry points for Lore workflows."""

from __future__ import annotations

import os
import queue
import threading
from typing import Any, Callable

import bpy
from bpy.props import BoolProperty, EnumProperty, StringProperty

from . import actions, blendiff_support, runtime
from .core import blendiff as blendiff_core, models, views, workflows
from .ui_utils import shorten_middle, wrapped_lines

_NO_BRANCH = "__lore_no_branch__"
_NO_REVISION = "__lore_no_revision__"
_MODAL_EVENT_INTERVAL = 0.1


def _resolution_or_report(operator, context) -> str | None:
    resolution = runtime.get_resolution()
    if resolution.ok:
        return resolution.path
    operator.report({"ERROR"}, resolution.error or "The Lore CLI is not available.")
    return None


def _state_for_availability() -> tuple[bool, bool]:
    file_path = bpy.data.filepath
    return bool(bpy.data.is_dirty), bool(file_path and os.path.isfile(file_path))


def _missing_library_paths() -> tuple[str, ...]:
    """Relative linked libraries that are absent from the working tree.

    Blender stores relative links with a ``//`` prefix.  Absolute paths and
    links outside the Lore workspace are ignored by the view helper.
    """

    file_path = bpy.data.filepath
    if not file_path:
        return ()
    try:
        libraries = list(bpy.data.libraries)
    except (AttributeError, RuntimeError):
        return ()
    library_paths: list[str] = []
    for library in libraries:
        if getattr(library, "packed_file", None) is not None:
            continue
        filepath = str(getattr(library, "filepath", "") or "")
        if filepath:
            library_paths.append(filepath)
    return views.missing_relative_libraries(file_path, library_paths)


def _has_relative_libraries() -> bool:
    """Whether the current .blend links any library with a ``//`` path."""

    try:
        libraries = list(bpy.data.libraries)
    except (AttributeError, RuntimeError):
        return False
    for library in libraries:
        if getattr(library, "packed_file", None) is not None:
            continue
        if str(getattr(library, "filepath", "") or "").startswith("//"):
            return True
    return False


def _draw_warning(layout, lines: list[str], *, icon: str = "ERROR") -> None:
    for index, line in enumerate(lines):
        row = layout.row()
        row.alert = True
        row.label(text=line, icon=icon if index == 0 else "NONE")


def _draw_wrapped_alert(layout, text: str, *, width: int = 56) -> None:
    for line in wrapped_lines(text, width=width, max_lines=8):
        row = layout.row()
        row.alert = True
        row.label(text=line)


def _close_to_empty() -> str:
    """Close the current file without saving it."""

    try:
        result = bpy.ops.wm.read_homefile(use_empty=True, load_ui=False)
    except Exception as exc:  # noqa: BLE001 - Blender operator exceptions
        return str(exc) or type(exc).__name__
    if "FINISHED" not in result:
        return f"Blender returned {sorted(result)}."
    return ""


def _open_mainfile(file_path: str) -> str:
    """Reload a file, returning an error string on failure."""

    try:
        result = bpy.ops.wm.open_mainfile(filepath=file_path, load_ui=False)
    except Exception as exc:  # noqa: BLE001 - Blender operator exceptions
        return str(exc) or type(exc).__name__
    if "FINISHED" not in result:
        return f"Blender returned {sorted(result)}."
    return ""


class _LoreModalMixin:
    """Run one worker and hold the UI while it is in flight.

    The worker itself is pure Python.  This mixin:

    * adds a modal timer/handler and consumes input events;
    * polls for the worker's result;
    * removes its timer, releases the mutation slot, and refreshes status.

    Subclasses implement ``_handle_modal_success``.  Failures share the same
    path in ``_handle_modal_failure``.
    """

    _lore_queue: queue.Queue | None
    _lore_thread: threading.Thread | None
    _lore_event_timer: Any = None
    _lore_wm: Any = None
    _lore_workspace: Any = None
    _lore_result: tuple[bool, Any] | None = None
    _lore_label: str = ""

    def _start_modal_job(
        self,
        context,
        label: str,
        job: Callable[[], Any],
    ):
        window_manager = context.window_manager
        window = context.window
        if window_manager is None or window is None:
            runtime.end_mutation()
            self.report({"ERROR"}, "This operation needs an active Blender window.")
            return {"CANCELLED"}

        result_queue: queue.Queue = queue.Queue(maxsize=1)
        self._lore_queue = result_queue
        self._lore_result = None
        self._lore_label = label
        self._lore_wm = window_manager
        self._lore_workspace = getattr(context, "workspace", None)

        try:
            self._lore_event_timer = window_manager.event_timer_add(
                _MODAL_EVENT_INTERVAL,
                window=window,
            )
            window_manager.modal_handler_add(self)
        except Exception as exc:  # noqa: BLE001 - Blender context failure
            self._remove_modal_timer()
            runtime.end_mutation()
            runtime.set_notice(
                "The Lore operation could not be started.",
                str(exc),
                is_error=True,
            )
            self.report({"ERROR"}, "The Lore operation could not be started.")
            return {"CANCELLED"}

        def worker() -> None:
            try:
                value = job()
            except BaseException as exc:  # noqa: BLE001 - marshal to main thread
                result_queue.put((False, exc))
            else:
                result_queue.put((True, value))

        self._lore_thread = threading.Thread(
            target=worker,
            name="lore-mutation",
            daemon=True,
        )
        self._lore_thread.start()
        try:
            if self._lore_workspace is not None:
                self._lore_workspace.status_text_set(f"Lore: {label}...")
        except (AttributeError, ReferenceError, RuntimeError):
            pass
        runtime.tag_redraw()
        return {"RUNNING_MODAL"}

    def _remove_modal_timer(self) -> None:
        workspace = self._lore_workspace
        self._lore_workspace = None
        if workspace is not None:
            try:
                workspace.status_text_set(None)
            except (AttributeError, ReferenceError, RuntimeError):
                pass

        timer = self._lore_event_timer
        window_manager = self._lore_wm
        self._lore_event_timer = None
        self._lore_wm = None
        if timer is not None and window_manager is not None:
            try:
                window_manager.event_timer_remove(timer)
            except (AttributeError, ReferenceError, RuntimeError):
                pass

    def _handle_modal_failure(self, context, exc: BaseException):
        self._remove_modal_timer()
        runtime.end_mutation()
        summary, detail = runtime.error_summary(exc)
        runtime.set_notice(summary, detail, is_error=True)
        self.report({"ERROR"}, summary)
        runtime.request_refresh()
        return {"FINISHED"}

    def _finish_with_notice(
        self,
        context,
        summary: str,
        detail: str = "",
        *,
        is_error: bool = False,
    ):
        self._remove_modal_timer()
        runtime.end_mutation()
        runtime.set_notice(summary, detail, is_error=is_error)
        runtime.request_refresh()
        return {"FINISHED"}

    def modal(self, context, event):
        if event.type != "TIMER":
            # Consume input while a mutating Lore operation is running.  In
            # particular there is no Escape-to-cancel path: aborting a Lore
            # client mid-write and then resuming edits would be unsafe.
            return {"RUNNING_MODAL"}

        if self._lore_result is None:
            if self._lore_queue is None:
                return self._handle_modal_failure(
                    context,
                    RuntimeError("The Lore worker is no longer available."),
                )
            try:
                self._lore_result = self._lore_queue.get_nowait()
            except queue.Empty:
                return {"RUNNING_MODAL"}

        succeeded, value = self._lore_result
        if not succeeded:
            return self._handle_modal_failure(context, value)
        try:
            return self._handle_modal_success(context, value)
        except Exception as exc:  # noqa: BLE001 - always release the modal
            return self._handle_modal_failure(context, exc)

    def cancel(self, context):
        # Blender can cancel a modal operator when, for example, a file is
        # loaded.  Make sure a cancellation can never leave the mutation slot
        # occupied.  Modal cancel callbacks must return None.
        self._remove_modal_timer()
        runtime.end_mutation()
        runtime.request_refresh()
        return None


class LORE_OT_refresh(bpy.types.Operator):
    bl_idname = "lore.refresh"
    bl_label = "Refresh Status"
    bl_description = "Refresh Lore status and the local branch list"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        if not runtime.get_resolution().ok:
            self.report({"ERROR"}, "The Lore CLI is not available.")
            return {"CANCELLED"}
        runtime.request_refresh()
        return {"FINISHED"}


class LORE_OT_open_preferences(bpy.types.Operator):
    bl_idname = "lore.open_preferences"
    bl_label = "Open Add-on Preferences"
    bl_description = "Open the Lore for Blender preferences"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        try:
            bpy.ops.preferences.addon_show(module=__package__)
        except (AttributeError, RuntimeError) as exc:
            self.report({"ERROR"}, f"Could not open the add-on preferences: {exc}")
            return {"CANCELLED"}
        return {"FINISHED"}


class LORE_OT_use_path(bpy.types.Operator):
    bl_idname = "lore.use_path"
    bl_label = "Use PATH"
    bl_description = "Clear the executable override and use lore from PATH"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        addon = context.preferences.addons.get(__package__)
        if addon is None:
            self.report({"ERROR"}, "The add-on preferences are not available.")
            return {"CANCELLED"}
        addon.preferences.lore_binary = ""
        return {"FINISHED"}


class LORE_OT_test_cli(bpy.types.Operator):
    bl_idname = "lore.test_cli"
    bl_label = "Test Lore CLI"
    bl_description = "Check that the configured Lore executable responds and report its version"
    bl_options = {"INTERNAL"}

    def execute(self, context):
        runtime.request_cli_health()
        return {"FINISHED"}


class LORE_OT_commit(_LoreModalMixin, bpy.types.Operator):
    bl_idname = "lore.commit"
    bl_label = "Save & Commit"
    bl_description = "Save the current .blend, stage only that file, and commit it locally"
    bl_options = {"REGISTER"}

    message: StringProperty(
        name="Commit Message",
        description="Message for the new Lore revision",
        default="",
    )

    def invoke(self, context, event):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        executable = _resolution_or_report(self, context)
        if executable is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.commit_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            file_exists=file_exists,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        self.message = f"Update {os.path.basename(bpy.data.filepath)}"
        return context.window_manager.invoke_props_dialog(
            self,
            width=460,
            title="Save & Commit",
            confirm_text="Save & Commit",
        )

    def draw(self, context):
        layout = self.layout
        layout.label(
            text=shorten_middle(os.path.basename(bpy.data.filepath), 54),
            icon="FILE_BLEND",
        )
        layout.prop(self, "message")
        layout.separator()
        _draw_wrapped_alert(
            layout,
            "The current .blend is saved first. Only this file may be staged for the "
            "commit; other staged files block it. The commit stays local.",
        )

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        executable = _resolution_or_report(self, context)
        if executable is None:
            return {"CANCELLED"}

        message = self.message.strip()
        if not message:
            self.report({"ERROR"}, "Enter a commit message.")
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.commit_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            file_exists=file_exists,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        if runtime.mutation_active() or not runtime.begin_mutation("Saving and committing the current file"):
            self.report({"ERROR"}, runtime.mutation_block_reason() or "Another Lore operation is in progress.")
            return {"CANCELLED"}

        runtime.clear_notice()

        if bpy.data.is_dirty:
            # Save & Commit is the only place the add-on stamps BlenDiff
            # object identities.  Diffing itself stays read-only.
            blendiff_support.stamp_scene_identities()
            try:
                result = bpy.ops.wm.save_mainfile()
            except RuntimeError as exc:
                runtime.end_mutation()
                runtime.set_notice("Could not save the current .blend.", str(exc), is_error=True)
                self.report({"ERROR"}, "Could not save the current .blend.")
                runtime.request_refresh()
                return {"CANCELLED"}
            if "FINISHED" not in result:
                runtime.end_mutation()
                runtime.set_notice(
                    "Saving the current .blend was cancelled.",
                    is_error=True,
                )
                runtime.request_refresh()
                return {"CANCELLED"}

        file_path = bpy.data.filepath
        resolution = runtime.get_resolution(force=True)
        if not resolution.ok:
            runtime.end_mutation()
            runtime.set_notice(
                resolution.error or "The Lore CLI is not available.",
                is_error=True,
            )
            runtime.request_refresh()
            self.report({"ERROR"}, "The Lore CLI is not available.")
            return {"CANCELLED"}
        executable = resolution.path
        assert executable is not None

        def job():
            return workflows.commit_file(executable, file_path, message)

        return self._start_modal_job(context, "Saving and committing the current file", job)

    def _handle_modal_success(self, context, outcome):
        file_name = os.path.basename(bpy.data.filepath)
        self._remove_modal_timer()
        runtime.end_mutation()
        runtime.set_notice(
            f"Committed {file_name} to {outcome.branch_name} at revision #{outcome.revision_number}.",
            "The commit is local; it has not been pushed.",
        )
        runtime.request_refresh()
        return {"FINISHED"}


def _branch_options(self, context):
    branches = runtime.branches_for_picker()
    items = [
        (
            branch.name,
            branch.name,
            "Switch to this local branch",
        )
        for branch in branches
        if not branch.is_current and not branch.archived
    ]
    if not items:
        items.append((_NO_BRANCH, "No other local branch", "The branch list has no alternate"))
    return items


class LORE_OT_switch_branch(_LoreModalMixin, bpy.types.Operator):
    bl_idname = "lore.switch_branch"
    bl_label = "Change Branch"
    bl_description = "Switch the Lore workspace to another local branch and reload the current .blend"
    bl_options = {"REGISTER"}

    branch: EnumProperty(
        name="Branch",
        description="Local branch to switch to",
        items=_branch_options,
    )

    def invoke(self, context, event):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        if _resolution_or_report(self, context) is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.branch_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            file_exists=file_exists,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        branches = [branch for branch in runtime.branches_for_picker() if not branch.is_current]
        if not branches:
            self.report({"ERROR"}, "There is no other local branch to switch to.")
            return {"CANCELLED"}
        names = {branch.name for branch in branches}
        if self.branch not in names:
            self.branch = branches[0].name

        return context.window_manager.invoke_props_dialog(
            self,
            width=460,
            title="Change Branch",
            confirm_text="Switch Branch",
        )

    def draw(self, context):
        layout = self.layout
        bundle = runtime.current_bundle()
        current = bundle.snapshot.repo.branch_name if bundle is not None else "(unknown)"
        layout.label(text=f"Current branch: {current}")
        layout.prop(self, "branch")
        layout.separator()
        _draw_wrapped_alert(
            layout,
            "Only local branches are listed. Lore can synchronize the target branch from "
            "its remote. The current .blend is reloaded from the target branch; the current "
            "file must have no unsaved or uncommitted changes.",
        )
        layout.label(text="If this .blend is absent on the target branch, it closes.")

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        executable = _resolution_or_report(self, context)
        if executable is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.branch_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            file_exists=file_exists,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        if self.branch == _NO_BRANCH:
            self.report({"ERROR"}, "Choose a branch to switch to.")
            return {"CANCELLED"}
        available_names = {
            branch.name
            for branch in runtime.branches_for_picker()
            if not branch.is_current and not branch.archived
        }
        if self.branch not in available_names:
            self.report(
                {"ERROR"},
                "That branch is no longer in the local branch list. Refresh and try again.",
            )
            return {"CANCELLED"}

        if runtime.mutation_active() or not runtime.begin_mutation("Switching branches"):
            self.report({"ERROR"}, runtime.mutation_block_reason() or "Another Lore operation is in progress.")
            return {"CANCELLED"}
        runtime.clear_notice()

        file_path = bpy.data.filepath
        branch_name = self.branch

        def job():
            return workflows.switch_branch(executable, file_path, branch_name)

        return self._start_modal_job(context, f"Switching to {branch_name}", job)

    def _handle_modal_success(self, context, outcome):
        self._remove_modal_timer()
        runtime.end_mutation()

        file_path = bpy.data.filepath
        file_name = os.path.basename(file_path) if file_path else "the .blend"
        branch_name = outcome.branch_name

        if file_path and os.path.isfile(file_path):
            # This notice is placed before the load so it survives Blender
            # cancelling this modal operator while opening another file.
            runtime.set_notice(
                f"Switched to {branch_name} and reloaded {file_name}.",
            )
            error = _open_mainfile(file_path)
            if not error:
                runtime.request_refresh()
                return {"FINISHED"}

            close_error = _close_to_empty()
            detail = f"{error}\nThe old branch's file was closed so it cannot be saved over the new branch by accident."
            if close_error:
                detail += f"\nCould not close to an empty session: {close_error}"
            runtime.set_notice(
                f"Switched to {branch_name}, but {file_name} could not be reloaded.",
                detail,
                is_error=True,
            )
            runtime.request_refresh()
            return {"FINISHED"}

        runtime.set_notice(
            f"Switched to {branch_name}, but {file_name} is not present on that branch.",
            "Blender was closed to an empty session. Switch back to reopen the file from its branch.",
            is_error=True,
        )
        error = _close_to_empty()
        if error:
            runtime.set_notice(
                f"Switched to {branch_name}, but {file_name} is not present on that branch.",
                f"The file could not be opened, and Blender could not close the old session: {error}",
                is_error=True,
            )
        runtime.request_refresh()
        return {"FINISHED"}


class LORE_OT_discard(_LoreModalMixin, bpy.types.Operator):
    bl_idname = "lore.discard"
    bl_label = "Discard Local Changes"
    bl_description = "Discard local changes to the current .blend and reload it from Lore"
    bl_options = {"REGISTER"}

    def invoke(self, context, event):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        if _resolution_or_report(self, context) is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.discard_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        return context.window_manager.invoke_props_dialog(
            self,
            width=460,
            title="Discard Local Changes",
            confirm_text="Discard & Reload",
        )

    def draw(self, context):
        layout = self.layout
        file_name = os.path.basename(bpy.data.filepath)
        layout.label(text=shorten_middle(file_name, 54), icon="FILE_BLEND")

        lines = [
            "Any staged or uncommitted Lore changes to this file are permanently discarded.",
            "The .blend is reloaded from the current branch's committed revision.",
        ]
        if bpy.data.is_dirty:
            lines.append("Unsaved Blender changes will also be lost.")
        lines.append("This cannot be undone.")
        layout.separator()
        _draw_warning(layout, lines)

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        executable = _resolution_or_report(self, context)
        if executable is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.discard_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        if runtime.mutation_active() or not runtime.begin_mutation("Discarding local changes"):
            self.report({"ERROR"}, runtime.mutation_block_reason() or "Another Lore operation is in progress.")
            return {"CANCELLED"}
        runtime.clear_notice()

        file_path = bpy.data.filepath

        def job():
            return workflows.discard_file(executable, file_path)

        return self._start_modal_job(context, "Restoring the file from Lore", job)

    def _handle_modal_success(self, context, outcome):
        self._remove_modal_timer()
        runtime.end_mutation()

        file_path = bpy.data.filepath
        file_name = os.path.basename(file_path) if file_path else "the .blend"
        if outcome.reset_ran:
            summary = f"Restored {file_name} from the current branch revision."
        else:
            summary = f"Reloaded {file_name}; no Lore changes were present."
        if bpy.data.is_dirty:
            summary += " Unsaved Blender changes were discarded."

        runtime.set_notice(summary)

        if file_path and os.path.isfile(file_path):
            error = _open_mainfile(file_path)
            if not error:
                runtime.request_refresh()
                return {"FINISHED"}
            close_error = _close_to_empty()
            detail = error
            if close_error:
                detail += f"\nCould not close to an empty session: {close_error}"
            runtime.set_notice(
                f"Restored {file_name} on disk, but Blender could not reload it.",
                detail,
                is_error=True,
            )
            runtime.request_refresh()
            return {"FINISHED"}

        runtime.set_notice(
            f"{file_name} was restored, but it could not be found on disk to reload.",
            is_error=True,
        )
        runtime.request_refresh()
        return {"FINISHED"}


class LORE_OT_sync_view(_LoreModalMixin, bpy.types.Operator):
    bl_idname = "lore.sync_view"
    bl_label = "Sync View for Missing Libraries"
    bl_description = (
        "Add missing relative linked libraries to the Lore view and sync them into "
        "the working tree. Absolute library paths are ignored"
    )
    bl_options = {"REGISTER"}

    _lore_requested_paths: tuple[str, ...] = ()

    def invoke(self, context, event):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        if _resolution_or_report(self, context) is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.sync_view_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            file_exists=file_exists,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        if not _missing_library_paths():
            runtime.set_notice(
                "No missing linked libraries to add to the Lore view.",
                "Every relative linked library is already on disk.",
            )
            return {"FINISHED"}

        return context.window_manager.invoke_props_dialog(
            self,
            width=460,
            title="Sync View for Missing Libraries",
            confirm_text="Sync View",
        )

    def draw(self, context):
        layout = self.layout
        file_name = os.path.basename(bpy.data.filepath)
        layout.label(text=shorten_middle(file_name, 54), icon="FILE_BLEND")

        missing = _missing_library_paths()
        box = layout.box()
        box.label(text=f"Missing linked libraries: {len(missing)}", icon="LINKED")
        for relative_path in missing[:6]:
            box.label(text=shorten_middle(relative_path, 54), icon="NONE")
        if len(missing) > 6:
            box.label(text=f"... and {len(missing) - 6} more")

        layout.separator()
        _draw_wrapped_alert(
            layout,
            "These relative library paths are added to the existing Lore view, then Lore "
            "syncs the workspace to the branch's latest revision. Absolute library links "
            "are ignored. The current .blend is reloaded after the sync.",
        )

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        executable = _resolution_or_report(self, context)
        if executable is None:
            return {"CANCELLED"}

        unsaved, file_exists = _state_for_availability()
        availability = actions.sync_view_availability(
            runtime.current_bundle(),
            unsaved=unsaved,
            file_exists=file_exists,
            busy=runtime.has_work(),
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        missing = _missing_library_paths()
        if not missing:
            runtime.set_notice(
                "No missing linked libraries to add to the Lore view.",
                "Every relative linked library is already on disk.",
            )
            return {"FINISHED"}

        if runtime.mutation_active() or not runtime.begin_mutation("Synchronizing the Lore view"):
            self.report({"ERROR"}, runtime.mutation_block_reason() or "Another Lore operation is in progress.")
            return {"CANCELLED"}
        runtime.clear_notice()

        file_path = bpy.data.filepath
        self._lore_requested_paths = missing

        def job():
            return workflows.sync_view_for_libraries(executable, file_path, missing)

        return self._start_modal_job(context, "Synchronizing the Lore view", job)

    def _handle_modal_success(self, context, outcome):
        self._remove_modal_timer()
        runtime.end_mutation()

        file_path = bpy.data.filepath
        file_name = os.path.basename(file_path) if file_path else "the .blend"
        requested = self._lore_requested_paths

        still_missing: tuple[str, ...] = ()
        if file_path:
            root = models.find_repo_root(file_path)
            if root is not None:
                still_missing = views.paths_missing_on_disk(root, requested)

        if still_missing:
            summary = (
                f"Synced the Lore view, but {len(still_missing)} of {len(requested)} "
                "library link(s) are still missing."
            )
            detail = "\n".join(still_missing)
            detail += "\nThey may not exist on this revision, or Lore left them out."
            runtime.set_notice(summary, detail, is_error=True)
        else:
            summary = f"Synced the Lore view for {len(requested)} missing library link(s)."
            if outcome.added_rules:
                detail = "Added view rules:\n" + "\n".join(outcome.added_rules)
            else:
                detail = "The missing libraries were already listed in the Lore view."
            runtime.set_notice(summary, detail)

        if file_path and os.path.isfile(file_path):
            error = _open_mainfile(file_path)
            if not error:
                runtime.request_refresh()
                return {"FINISHED"}
            close_error = _close_to_empty()
            reload_detail = error
            if close_error:
                reload_detail += f"\nCould not close to an empty session: {close_error}"
            runtime.set_notice(
                f"Synced the Lore view, but {file_name} could not be reloaded.",
                reload_detail,
                is_error=True,
            )
            runtime.request_refresh()
            return {"FINISHED"}

        runtime.set_notice(
            f"Synced the Lore view, but {file_name} is not present on disk.",
            "Blender was closed to an empty session. Switch back or reopen the file from Lore.",
            is_error=True,
        )
        error = _close_to_empty()
        if error:
            runtime.set_notice(
                f"Synced the Lore view, but {file_name} is not present on disk.",
                f"The file could not be opened, and Blender could not close the old session: {error}",
                is_error=True,
            )
        runtime.request_refresh()
        return {"FINISHED"}


def _revision_options(self, context):
    bundle = runtime.current_bundle()
    revisions = bundle.revisions if bundle is not None else ()
    items = [
        (
            str(revision.revision_number),
            revision.label(),
            revision.message or revision.action or "Lore revision",
        )
        for revision in revisions
    ]
    if not items:
        items.append(
            (
                _NO_REVISION,
                "No committed revisions",
                "No revision history for this file",
            )
        )
    return items


class LORE_OT_diff_revision(_LoreModalMixin, bpy.types.Operator):
    bl_idname = "lore.diff_revision"
    bl_label = "Diff Revision"
    bl_description = (
        "Compare a Lore revision of the current .blend with the current scene using "
        "BlenDiff"
    )
    bl_options = {"REGISTER"}

    revision: EnumProperty(
        name="Revision",
        description="Lore revision to compare with the current scene",
        items=_revision_options,
    )
    open_report: BoolProperty(
        name="Open HTML Report",
        description=(
            "Open the generated BlenDiff HTML report in the default browser when "
            "the diff finishes"
        ),
        default=True,
    )

    _lore_open_report: bool = False

    def _selected_revision(self):
        bundle = runtime.current_bundle()
        if bundle is None:
            return None
        for revision in bundle.revisions:
            if str(revision.revision_number) == self.revision:
                return revision
        return None

    def _availability(self):
        support = blendiff_support.get_support()
        return actions.diff_availability(
            runtime.current_bundle(),
            busy=runtime.has_work(),
            blendiff_ready=support.ready,
            blendiff_message=support.message,
        )

    def invoke(self, context, event):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        if _resolution_or_report(self, context) is None:
            return {"CANCELLED"}

        availability = self._availability()
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        bundle = runtime.current_bundle()
        revisions = bundle.revisions if bundle is not None else ()
        if not revisions:
            self.report({"ERROR"}, "This .blend has no committed Lore revisions to diff.")
            return {"CANCELLED"}
        if not any(str(item.revision_number) == self.revision for item in revisions):
            self.revision = str(revisions[0].revision_number)

        return context.window_manager.invoke_props_dialog(
            self,
            width=500,
            title="Diff Revision",
            confirm_text="Diff",
        )

    def draw(self, context):
        layout = self.layout
        layout.label(
            text=shorten_middle(os.path.basename(bpy.data.filepath), 54),
            icon="FILE_BLEND",
        )
        layout.prop(self, "revision")
        entry = self._selected_revision()
        if entry is not None:
            detail = entry.message or entry.action or "Lore revision"
            layout.label(text=shorten_middle(detail, 58), icon="INFO")
        layout.prop(self, "open_report")
        layout.separator()

        support = blendiff_support.get_support()
        lines = [
            "The selected revision is compared with the current Blender scene, "
            "including unsaved changes.",
        ]
        if support.version:
            lines.append(
                f"BlenDiff {support.version} writes an HTML report outside the Lore "
                "working tree."
            )
        if _has_relative_libraries():
            lines.append(
                "Relative linked libraries are loaded from the current working copy, "
                "not from the selected revision."
            )
        for index, text in enumerate(wrapped_lines("\n".join(lines), width=58, max_lines=7)):
            layout.label(text=text, icon="INFO" if index == 0 else "NONE")

    def execute(self, context):
        if not bpy.data.filepath:
            self.report({"ERROR"}, "Save the .blend inside a Lore workspace first.")
            return {"CANCELLED"}
        executable = _resolution_or_report(self, context)
        if executable is None:
            return {"CANCELLED"}

        support = blendiff_support.get_support()
        availability = actions.diff_availability(
            runtime.current_bundle(),
            busy=runtime.has_work(),
            blendiff_ready=support.ready,
            blendiff_message=support.message,
        )
        if not availability.allowed:
            self.report({"ERROR"}, availability.reason)
            return {"CANCELLED"}

        revision = self._selected_revision()
        if revision is None:
            self.report({"ERROR"}, "Choose a Lore revision to diff.")
            return {"CANCELLED"}

        file_path = bpy.data.filepath
        try:
            current_snapshot = blendiff_support.capture_current_scene()
            functions = blendiff_support.get_diff_functions(support)
        except Exception as exc:  # noqa: BLE001 - BlenDiff failure before the job
            summary, detail = runtime.error_summary(exc)
            runtime.set_notice(summary, detail, is_error=True)
            self.report({"ERROR"}, summary)
            return {"CANCELLED"}

        if runtime.mutation_active() or not runtime.begin_mutation("Diffing a revision"):
            self.report(
                {"ERROR"},
                runtime.mutation_block_reason() or "Another Lore operation is in progress.",
            )
            return {"CANCELLED"}
        runtime.clear_notice()

        cache_path = blendiff_core.revision_cache_path(file_path, revision.revision)
        report_path = blendiff_support.build_report_path(file_path, revision)
        blender_binary = bpy.app.binary_path
        package_dir = support.package_dir
        self._lore_open_report = bool(self.open_report)

        def job():
            return blendiff_support.diff_against_revision(
                executable=executable,
                blend_file=file_path,
                revision=revision,
                cache_path=cache_path,
                report_path=report_path,
                blender_binary=blender_binary,
                package_dir=package_dir,
                current_snapshot=current_snapshot,
                functions=functions,
            )

        return self._start_modal_job(
            context,
            f"Diffing revision #{revision.revision_number}",
            job,
        )

    def _handle_modal_success(self, context, outcome):
        self._remove_modal_timer()
        runtime.end_mutation()

        if outcome.has_changes:
            summary = (
                f"Diff revision #{outcome.revision_number} ({outcome.revision_short}) "
                f"vs current scene: {outcome.summary}"
            )
        else:
            summary = (
                f"Revision #{outcome.revision_number} ({outcome.revision_short}) "
                "matches the current scene."
            )
        detail_lines = [f"HTML report: {outcome.report_path}"]
        if outcome.warnings:
            detail_lines.append(
                "Blender reported missing linked data while reading the revision."
            )
        if self._lore_open_report:
            try:
                result = bpy.ops.wm.path_open(filepath=outcome.report_path)
                if "FINISHED" not in result:
                    detail_lines.append("The HTML report could not be opened automatically.")
            except Exception as exc:  # noqa: BLE001 - opening the browser is optional
                detail_lines.append(f"The HTML report could not be opened: {exc}")

        runtime.set_notice(summary, "\n".join(detail_lines))
        runtime.request_refresh()
        return {"FINISHED"}


classes = (
    LORE_OT_refresh,
    LORE_OT_open_preferences,
    LORE_OT_use_path,
    LORE_OT_test_cli,
    LORE_OT_commit,
    LORE_OT_switch_branch,
    LORE_OT_discard,
    LORE_OT_sync_view,
    LORE_OT_diff_revision,
)
