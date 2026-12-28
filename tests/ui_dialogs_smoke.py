"""GUI dialog smoke test.  Set LORE_BLENDER_DIALOG to commit|branch|discard."""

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
MODE = os.environ["LORE_BLENDER_DIALOG"]
LOG = OUT / f"dialog-{MODE}.log"
DEADLINE = time.time() + 20.0
state = {"phase": "wait_ready", "shot": False, "invoked": False}


def log(message: str) -> None:
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(message + "\n")


def take_screenshot():
    try:
        result = bpy.ops.screen.screenshot(filepath=str(OUT / f"04_{MODE}_dialog.png"))
        log(f"screenshot={result}")
    except Exception:
        log("screenshot failed:\n" + traceback.format_exc())
    bpy.ops.wm.quit_blender()
    return None


def tick():
    try:
        addon = importlib.import_module(ADDON)
        runtime = addon.runtime
        if time.time() > DEADLINE:
            log("timeout")
            bpy.ops.wm.quit_blender()
            return None
        if runtime.has_work() or runtime.current_bundle() is None:
            return 0.25

        bundle = runtime.current_bundle()
        if state["phase"] == "wait_ready":
            log(
                f"mode={MODE} branch={bundle.snapshot.repo.branch_name} "
                f"file={bundle.snapshot.file} unsaved={bpy.data.is_dirty}"
            )
            if MODE == "branch":
                state["phase"] = "done"
                log("invoking branch dialog")
                bpy.app.timers.register(take_screenshot, first_interval=0.9, persistent=True)
                state["invoked"] = True
                result = bpy.ops.lore.switch_branch("INVOKE_DEFAULT")
                log(f"invoke returned {result}")
                return None

            bpy.ops.mesh.primitive_cube_add()
            bpy.context.object.name = f"DialogTest_{MODE}"
            bpy.ops.ed.undo_push(message="dialog test edit")
            log(f"made dirty: unsaved={bpy.data.is_dirty}")
            state["phase"] = "wait_dirty"
            return 0.25

        if state["phase"] == "wait_dirty":
            if not bpy.data.is_dirty:
                return 0.25
            state["phase"] = "done"
            log("invoking " + MODE + " dialog")
            bpy.app.timers.register(take_screenshot, first_interval=0.9, persistent=True)
            if MODE == "commit":
                result = bpy.ops.lore.commit("INVOKE_DEFAULT")
            elif MODE == "discard":
                result = bpy.ops.lore.discard("INVOKE_DEFAULT")
            else:
                log("unknown mode")
                bpy.ops.wm.quit_blender()
                return None
            log(f"invoke returned {result}")
            return None
        return 0.5
    except Exception:
        log("EXC\n" + traceback.format_exc())
        bpy.ops.wm.quit_blender()
        return None


LOG.write_text("", encoding="utf-8")
bpy.app.timers.register(tick, first_interval=0.8, persistent=True)
