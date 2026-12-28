"""Drive the add-on's real GUI operators on the fixture repository.

Run this through Blender (not Python).  It bypasses the confirmation dialogs
with ``EXEC_DEFAULT`` but still goes through each operator's validation,
background worker, modal handler, file reload and status refresh.
"""

from __future__ import annotations

import importlib
import os
import time
import traceback
from pathlib import Path

import bpy

ADDON = "bl_ext.user_default.lore_for_blender"
OUT = Path(os.environ["LORE_BLENDER_TEST_OUT"])
OUT.mkdir(parents=True, exist_ok=True)
LOG = OUT / "workflow-smoke.log"
DEADLINE = time.time() + 55

phase = "wait_ready"
current = None


def log(message: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"[{stamp}] {message}\n")
    print(f"[UI-SMOKE] {message}")


def fail(message: str) -> None:
    log("FAILED: " + message)
    bpy.ops.wm.quit_blender()


def objects() -> list[str]:
    return sorted(bpy.data.objects.keys())


def call(operator, **kwargs) -> None:
    try:
        result = operator("EXEC_DEFAULT", **kwargs)
        log(f"operator returned {result}")
        if "CANCELLED" in result:
            runtime = current.runtime
            notice = runtime.current_notice()
            fail(f"operator returned CANCELLED; notice={notice!r}")
    except Exception:
        fail("operator raised:\n" + traceback.format_exc())


def tick():
    global phase, current
    try:
        if time.time() > DEADLINE:
            fail(f"timed out in phase {phase}")
            return None

        current = importlib.import_module(ADDON)
        runtime = current.runtime
        addon_actions = current.actions
        bundle = runtime.current_bundle()
        busy = runtime.has_work()
        notice = runtime.current_notice()

        if phase == "wait_ready":
            if busy or bundle is None:
                return 0.25
            repo = bundle.snapshot.repo
            log(
                f"ready branch={repo.branch_name} revision={repo.revision_number} "
                f"file={bundle.snapshot.file} objects={objects()} unsaved={bpy.data.is_dirty}"
            )
            if repo.branch_name != "main" or bundle.snapshot.file is not None:
                fail("fixture is not a clean main working tree")
                return None
            # Unsaved change for the add-on to save before staging.  Use an
            # operator so Blender's undo/dirty tracking sees the edit.
            bpy.ops.mesh.primitive_cube_add()
            bpy.context.object.name = "AutoCommittedCube"
            bpy.ops.ed.undo_push(message="Lore smoke edit")
            log(f"modified unsaved={bpy.data.is_dirty}")
            phase = "wait_commit_ready"
            return 0.25

        if phase == "wait_commit_ready":
            if busy or bundle is None:
                return 0.25
            if not bpy.data.is_dirty:
                return 0.25
            log("unsaved flag is now set; calling commit")
            phase = "wait_commit"
            call(bpy.ops.lore.commit, message="GUI smoke commit")
            return 0.25

        if phase == "wait_commit":
            if busy:
                return 0.25
            if notice is None:
                return 0.25
            if notice.is_error:
                fail(f"commit failed: {notice.message} | {notice.detail}")
                return None
            if not notice.message.startswith("Committed"):
                return 0.25
            if bundle is None:
                return 0.25
            repo = bundle.snapshot.repo
            log(
                f"commit done branch={repo.branch_name} revision={repo.revision_number} "
                f"file={bundle.snapshot.file} unsaved={bpy.data.is_dirty}"
            )
            if repo.revision_number < 2 or bundle.snapshot.file is not None:
                fail("commit did not leave the file clean at a newer revision")
                return None
            phase = "before_branch"
            return 0.25

        if phase == "before_branch":
            if busy or bundle is None:
                return 0.25
            names = {branch.name for branch in bundle.branches}
            if "feature" not in names:
                fail("feature branch is not in the branch cache")
                return None
            availability = addon_actions.branch_availability(
                bundle,
                unsaved=bool(bpy.data.is_dirty),
                file_exists=os.path.isfile(bpy.data.filepath),
                busy=busy,
            )
            if not availability.allowed:
                fail("branch switch unavailable: " + availability.reason)
                return None
            log("calling branch switch to feature")
            phase = "wait_branch"
            call(bpy.ops.lore.switch_branch, branch="feature")
            return 0.25

        if phase == "wait_branch":
            if busy or bundle is None:
                return 0.25
            if notice is not None and notice.is_error:
                fail(f"branch switch failed: {notice.message} | {notice.detail}")
                return None
            if bundle.snapshot.repo.branch_name != "feature":
                return 0.25
            if "FeatureCube" not in objects():
                return 0.25
            log(
                f"branch switch done branch={bundle.snapshot.repo.branch_name} "
                f"objects={objects()} unsaved={bpy.data.is_dirty} notice={notice!r}"
            )
            if bpy.data.is_dirty:
                fail("reloaded file is unexpectedly dirty")
                return None
            # Unsaved-only discard: the file is clean in Lore.
            bpy.ops.mesh.primitive_cube_add()
            bpy.context.object.name = "UnsavedToDiscard"
            bpy.ops.ed.undo_push(message="Lore smoke unsaved edit")
            log(f"added unsaved object objects={objects()} unsaved={bpy.data.is_dirty}")
            phase = "wait_discard_unsaved_ready"
            return 0.25

        if phase == "wait_discard_unsaved_ready":
            if busy or bundle is None:
                return 0.25
            if not bpy.data.is_dirty:
                return 0.25
            log("unsaved flag is now set; calling unsaved discard")
            phase = "wait_discard_unsaved"
            call(bpy.ops.lore.discard)
            return 0.25

        if phase == "wait_discard_unsaved":
            if busy or bundle is None:
                return 0.25
            if notice is not None and notice.is_error:
                fail(f"unsaved discard failed: {notice.message} | {notice.detail}")
                return None
            if notice is None or "Reloaded" not in notice.message:
                return 0.25
            if "UnsavedToDiscard" in objects():
                return 0.25
            log(
                f"unsaved discard done objects={objects()} unsaved={bpy.data.is_dirty} "
                f"notice={notice.message!r}"
            )
            # Saved dirty edit: discard must reset the file through Lore.
            bpy.ops.mesh.primitive_cube_add()
            bpy.context.object.name = "SavedToDiscard"
            result = bpy.ops.wm.save_mainfile()
            log(f"saved dirty test state result={result} unsaved={bpy.data.is_dirty}")
            phase = "wait_dirty_status"
            return 0.25

        if phase == "wait_dirty_status":
            if busy or bundle is None:
                return 0.25
            if bundle.snapshot.file is None:
                return 0.25
            log(f"dirty status file={bundle.snapshot.file.label()}")
            phase = "wait_discard_saved"
            call(bpy.ops.lore.discard)
            return 0.25

        if phase == "wait_discard_saved":
            if busy or bundle is None:
                return 0.25
            if notice is not None and notice.is_error:
                fail(f"saved discard failed: {notice.message} | {notice.detail}")
                return None
            if notice is None or "Restored" not in notice.message:
                return 0.25
            if "SavedToDiscard" in objects():
                return 0.25
            if bundle.snapshot.file is not None:
                return 0.25
            log(
                f"saved discard done objects={objects()} file={bundle.snapshot.file} "
                f"notice={notice.message!r}"
            )
            phase = "before_main"
            return 0.25

        if phase == "before_main":
            if busy or bundle is None:
                return 0.25
            availability = addon_actions.branch_availability(
                bundle,
                unsaved=bool(bpy.data.is_dirty),
                file_exists=os.path.isfile(bpy.data.filepath),
                busy=busy,
            )
            if not availability.allowed:
                fail("branch switch back unavailable: " + availability.reason)
                return None
            phase = "wait_main"
            call(bpy.ops.lore.switch_branch, branch="main")
            return 0.25

        if phase == "wait_main":
            if busy or bundle is None:
                return 0.25
            if notice is not None and notice.is_error:
                fail(f"branch switch back failed: {notice.message} | {notice.detail}")
                return None
            if bundle.snapshot.repo.branch_name != "main":
                return 0.25
            if "MainCube" not in objects():
                return 0.25
            log(
                f"branch switch back done branch={bundle.snapshot.repo.branch_name} "
                f"objects={objects()} unsaved={bpy.data.is_dirty} notice={notice!r}"
            )
            log("GUI_TEST_OK")
            bpy.ops.wm.quit_blender()
            return None

        fail(f"unknown phase {phase}")
    except Exception:
        fail("unexpected exception:\n" + traceback.format_exc())
    return None


LOG.write_text("", encoding="utf-8")
log("starting GUI workflow smoke")
bpy.app.timers.register(tick, first_interval=0.8, persistent=True)
