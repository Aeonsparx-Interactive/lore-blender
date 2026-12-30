"""Lore for Blender - manage the current .blend with Epic Games Lore."""

from __future__ import annotations

# Blender's Reload Scripts (F8) re-executes this module but leaves its
# submodules cached in sys.modules.  Re-executing __init__.py keeps the
# existing globals, so "bpy" in locals() marks a reload.
# https://developer.blender.org/docs/handbook/extensions/addon_dev_setup/#reloading-scripts
_needs_reload = "bpy" in locals()

import bpy

from . import (
    actions,
    blendiff_support,
    operators,
    panels,
    preferences,
    runtime,
    translations,
    ui_utils,
)
from .core import blendiff, cli, errors, i18n, models, views, workflows

if _needs_reload:
    import importlib

    # Dependencies first: reloading a module re-executes it in place, so
    # dependents re-import names from the already refreshed modules.
    for _module in (
        i18n,
        errors,
        models,
        cli,
        views,
        workflows,
        blendiff,
        ui_utils,
        blendiff_support,
        translations,
        runtime,
        actions,
        preferences,
        panels,
        operators,
    ):
        importlib.reload(_module)
    del _module
    print("Lore for Blender: reloaded add-on modules")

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
    try:
        bpy.app.translations.register(__name__, translations.translations_dict)
    except (ValueError, RuntimeError):
        pass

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

    try:
        bpy.app.translations.unregister(__name__)
    except (ValueError, RuntimeError):
        pass
