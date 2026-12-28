"""GUI edge case: switching to a branch where the open .blend is absent."""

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
LOG = OUT / "missing-file-smoke.log"
DEADLINE = time.time() + 30.0
phase = "wait_ready"


def log(message: str) -> None:
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"[{time.time():.2f}] {message}\n")


def finish(message: str) -> None:
    log(message)
    bpy.ops.wm.quit_blender()


def tick():
    global phase
    try:
        addon = importlib.import_module(ADDON)
        runtime = addon.runtime
        if time.time() > DEADLINE:
            finish(
                f"FAILED timeout phase={phase} filepath={bpy.data.filepath!r} "
                f"notice={runtime.current_notice()!r} busy={runtime.busy_label()!r}"
            )
            return None

        bundle = runtime.current_bundle()
        if phase == "wait_ready":
            if runtime.has_work() or bundle is None:
                return 0.25
            branches = {branch.name for branch in bundle.branches}
            log(
                f"ready branch={bundle.snapshot.repo.branch_name} branches={sorted(branches)} "
                f"filepath={bpy.data.filepath}"
            )
            if "empty" not in branches:
                finish("FAILED empty branch is missing from branch cache")
                return None
            phase = "wait_empty"
            try:
                result = bpy.ops.lore.switch_branch("EXEC_DEFAULT", branch="empty")
                log(f"switch operator returned {result}")
            except Exception:
                finish("FAILED switch operator raised:\n" + traceback.format_exc())
                return None
            return 0.25

        if phase == "wait_empty":
            if runtime.mutation_active():
                return 0.25
            notice = runtime.current_notice()
            if bpy.data.filepath == "":
                log(
                    f"empty session filepath='' objects={list(bpy.data.objects.keys())} "
                    f"notice={notice!r} work={runtime.has_work()}"
                )
                if notice is None:
                    finish("FAILED no notice after switching to the branch without the file")
                elif "not present" not in notice.message:
                    finish(f"FAILED unexpected notice: {notice!r}")
                elif list(bpy.data.objects.keys()):
                    finish("FAILED old data was left in the empty session")
                else:
                    finish("MISSING_FILE_TEST_OK")
                return None
            if notice is not None and notice.is_error and runtime.has_work() is False:
                finish(
                    f"FAILED branch switch error: {notice.message} | {notice.detail}; "
                    f"filepath={bpy.data.filepath}"
                )
                return None
            return 0.25

        finish("FAILED unknown phase")
    except Exception:
        finish("FAILED exception:\n" + traceback.format_exc())
    return None


LOG.write_text("", encoding="utf-8")
log("starting missing-file smoke")
bpy.app.timers.register(tick, first_interval=0.8, persistent=True)
