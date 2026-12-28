"""Open Blender's Add-on Preferences for Lore and capture the custom panel."""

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
LOG = OUT / "prefs-smoke.log"
state = {"step": 0, "at": 0.0, "lines": []}


def log(message: str) -> None:
    state["lines"].append(message)
    LOG.write_text("\n".join(state["lines"]) + "\n", encoding="utf-8")


def save_screenshots(prefix: str) -> None:
    for index, window in enumerate(bpy.context.window_manager.windows):
        area = window.screen.areas[0] if window.screen and window.screen.areas else None
        if area is None:
            continue
        path = OUT / f"{prefix}_{index}.png"
        try:
            with bpy.context.temp_override(window=window, area=area):
                result = bpy.ops.screen.screenshot(filepath=str(path))
            log(f"screenshot[{index}] {result} {path.name}")
        except Exception:
            log(f"screenshot[{index}] failed:\n{traceback.format_exc()}")


def tick():
    from importlib import import_module

    try:
        addon = import_module(ADDON)
        runtime = addon.runtime
        now = time.time()
        if state["step"] == 0:
            if now - state["at"] < 1.0:
                return 0.2
            log(f"resolution={runtime.get_resolution()}")
            log(f"health={runtime.get_health()}")
            try:
                result = bpy.ops.preferences.addon_show(module=ADDON)
                log(f"addon_show={result}")
            except Exception:
                log("addon_show failed:\n" + traceback.format_exc())
            state["step"] = 1
            state["at"] = now
            return 0.25

        if state["step"] == 1:
            if now - state["at"] < 1.0:
                return 0.25
            windows = list(bpy.context.window_manager.windows)
            log(f"windows={len(windows)}")
            for window in windows:
                log(
                    "window areas="
                    + repr([area.type for area in window.screen.areas])
                )
            save_screenshots("02_lore_prefs")
            # Exercise the invalid-executable error state.
            addon_prefs = bpy.context.preferences.addons[ADDON].preferences
            addon_prefs.lore_binary = str(OUT / "missing-lore.exe")
            log("set invalid lore_binary")
            state["step"] = 2
            state["at"] = now
            return 0.5

        if state["step"] == 2:
            if now - state["at"] < 1.0:
                return 0.25
            log(f"resolution_after={runtime.get_resolution()}")
            log(f"health_after={runtime.get_health()}")
            save_screenshots("03_lore_prefs_invalid")
            log("quitting")
            bpy.ops.wm.quit_blender()
            return None
        return 0.5
    except Exception:
        log("EXC\n" + traceback.format_exc())
        bpy.ops.wm.quit_blender()
        return None


LOG.write_text("", encoding="utf-8")
bpy.app.timers.register(tick, first_interval=1.0, persistent=True)
