"""Lore for Blender - manage the current .blend with Epic Games Lore."""

from __future__ import annotations

import bpy

from . import operators, panels, preferences, runtime

_CLASSES = (
    *preferences.classes,
    *operators.classes,
    *panels.classes,
)


@bpy.app.handlers.persistent
def _on_load_post(*args):
    runtime.request_refresh()


@bpy.app.handlers.persistent
def _on_save_post(*args):
    runtime.request_refresh()


def _startup_refresh():
    runtime.request_cli_health()
    runtime.request_refresh()
    return None


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)

    if _on_load_post not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load_post)
    if _on_save_post not in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.append(_on_save_post)

    runtime.enable()

    # Blender's add-on preferences object may not be reachable until
    # registration has returned.  Re-probe shortly afterwards so a saved
    # executable override is picked up on startup.
    if not bpy.app.timers.is_registered(_startup_refresh):
        bpy.app.timers.register(
            _startup_refresh,
            first_interval=0.25,
            persistent=True,
        )


def unregister():
    try:
        if bpy.app.timers.is_registered(_startup_refresh):
            bpy.app.timers.unregister(_startup_refresh)
    except (RuntimeError, ValueError):
        pass

    runtime.disable()

    if _on_load_post in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load_post)
    if _on_save_post in bpy.app.handlers.save_post:
        bpy.app.handlers.save_post.remove(_on_save_post)

    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
