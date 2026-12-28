"""Blender GUI smoke script: wait for status, draw the Lore panel, screenshot."""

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
LOG = OUT_DIR / "panel-smoke.log"
DEADLINE = time.time() + 12.0


def _write(lines: list[str]) -> None:
    LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")


def run():
    from importlib import import_module

    lines: list[str] = []
    try:
        addon = import_module(ADDON)
        runtime = addon.runtime
        if runtime.has_work() or runtime.current_bundle() is None:
            if time.time() > DEADLINE:
                lines.append("status did not become ready")
                lines.append(f"busy={runtime.has_work()} label={runtime.busy_label()}")
                lines.append(f"error={runtime.current_status_error()}")
                _write(lines)
                bpy.ops.wm.quit_blender()
                return None
            return 0.4

        lines.append(f"filepath={bpy.data.filepath}")
        lines.append(f"resolution={runtime.get_resolution()}")
        lines.append(f"health={runtime.get_health()}")
        lines.append(f"busy={runtime.has_work()} label={runtime.busy_label()}")
        lines.append(f"bundle={runtime.current_bundle()}")

        window_manager = bpy.context.window_manager
        window = bpy.context.window or window_manager.windows[0]
        area = next(area for area in window.screen.areas if area.type == "VIEW_3D")
        area.spaces.active.show_region_ui = True
        area.tag_redraw()

        # The N-panel category tab is selected by a UI click and Blender exposes
        # it read-only to Python.  A panel popup exercises the same draw() code
        # so we can verify the layout and catch any drawing exceptions.
        try:
            with bpy.context.temp_override(window=window, area=area):
                result = bpy.ops.wm.call_panel(name="LORE_PT_main", keep_open=False)
            lines.append(f"call_panel={result}")
        except Exception:
            lines.append("call_panel failed:\n" + traceback.format_exc())

        def take_screenshot():
            try:
                with bpy.context.temp_override(window=window, area=area):
                    shot = bpy.ops.screen.screenshot(
                        filepath=str(OUT_DIR / "01_lore_panel.png")
                    )
                lines.append(f"screenshot={shot}")
            except Exception:
                lines.append("screenshot failed:\n" + traceback.format_exc())
            _write(lines)
            bpy.ops.wm.quit_blender()
            return None

        bpy.app.timers.register(take_screenshot, first_interval=0.8, persistent=True)
    except Exception:
        lines.append(traceback.format_exc())
        _write(lines)
        bpy.ops.wm.quit_blender()
    return None


# Give the extension's persistent startup timer and status query time to run.
bpy.app.timers.register(run, first_interval=1.2, persistent=True)
