"""Blender GUI smoke script: diff a Lore revision with BlenDiff.

Requires BlenDiff ``>=0.9.0,<0.10.0`` installed and enabled in the isolated
profile alongside the extension, and a fixture repository whose ``.blend`` has
at least one committed revision (``tests/build_ui_fixture.py`` works).
"""

from __future__ import annotations

import importlib
import os
import time
import traceback
from pathlib import Path

import bpy

ADDON = "bl_ext.user_default.lore_for_blender"
OUT_DIR = Path(os.environ["LORE_BLENDER_TEST_OUT"])
OUT_DIR.mkdir(parents=True, exist_ok=True)
LOG = OUT_DIR / "diff-smoke.log"
DEADLINE = time.time() + 60

phase = "wait_ready"
notice_lines: list[str] = []


def log(message: str) -> None:
    stamp = time.strftime("%H:%M:%S")
    with LOG.open("a", encoding="utf-8") as handle:
        handle.write(f"[{stamp}] {message}\n")
    print(f"[DIFF-SMOKE] {message}")


def finish(ok: bool, message: str) -> None:
    log(("PASS: " if ok else "FAIL: ") + message)
    bpy.ops.wm.quit_blender()


def tick():
    global phase
    if time.time() > DEADLINE:
        finish(False, f"timed out in phase {phase}")
        return None
    try:
        addon = importlib.import_module(ADDON)
        runtime = addon.runtime
        support = addon.blendiff_support.get_support()
        bundle = runtime.current_bundle()
        busy = runtime.has_work()
        notice = runtime.current_notice()

        if phase == "wait_ready":
            if busy or bundle is None:
                return 0.25
            if not support.ready:
                finish(False, f"BlenDiff is not available: {support}")
                return None
            if not bundle.revisions:
                finish(False, f"fixture has no file revisions: {bundle.revision_error}")
                return None
            log(
                f"ready revisions={[rev.revision_number for rev in bundle.revisions]} "
                f"support={support.version}"
            )
            window = bpy.context.window or bpy.context.window_manager.windows[0]
            area = next(area for area in window.screen.areas if area.type == "VIEW_3D")
            with bpy.context.temp_override(window=window, area=area):
                result = bpy.ops.wm.call_panel(name="LORE_PT_main", keep_open=False)
            log(f"panel draw result={result}")

            bpy.ops.mesh.primitive_cube_add()
            bpy.context.object.name = "DiffSmokeCube"
            bpy.ops.ed.undo_push(message="Diff smoke unsaved edit")
            phase = "wait_diff_ready"
            return 0.25

        if phase == "wait_diff_ready":
            if busy or bundle is None or not bpy.data.is_dirty:
                return 0.25
            revision = bundle.revisions[-1]
            log(f"calling diff_revision revision={revision.revision_number}")
            phase = "wait_diff_done"
            result = bpy.ops.lore.diff_revision(
                "EXEC_DEFAULT",
                revision=str(revision.revision_number),
                open_report=False,
            )
            log(f"diff_revision returned {result}")
            if "CANCELLED" in result:
                finish(False, f"diff operator cancelled; notice={runtime.current_notice()!r}")
                return None
            return 0.25

        if phase == "wait_diff_done":
            if busy or notice is None:
                return 0.25
            if notice.is_error:
                finish(False, f"diff failed: {notice.message} | {notice.detail}")
                return None
            if not notice.message.startswith("Diff revision #"):
                return 0.25
            log(f"notice={notice.message!r} detail={notice.detail!r}")
            report_path = ""
            for line in notice.detail.splitlines():
                if line.startswith("HTML report: "):
                    report_path = line[len("HTML report: "):]
            if not report_path or not os.path.isfile(report_path):
                finish(False, f"report missing: {report_path!r}")
                return None
            html = Path(report_path).read_text(encoding="utf-8")
            if "DiffSmokeCube" not in html:
                finish(False, "report does not mention the unsaved object")
                return None
            if any(obj.get("_blendiff_id") for obj in bpy.context.scene.objects):
                finish(False, "diffing stamped identities into the scene")
                return None
            directory = os.path.dirname(bpy.data.filepath)
            leftovers = [name for name in os.listdir(directory) if name.endswith(".blendiffcache")]
            if leftovers:
                finish(False, f"cache leftovers: {leftovers}")
                return None
            finish(True, f"diff report written to {report_path}")
            return None

        finish(False, f"unknown phase {phase}")
        return None
    except Exception:
        finish(False, "exception:\n" + traceback.format_exc())
        return None


bpy.app.timers.register(tick, first_interval=0.5, persistent=True)
