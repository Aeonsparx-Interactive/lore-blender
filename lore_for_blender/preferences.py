"""Add-on preferences and Lore CLI diagnostics."""

from __future__ import annotations

import bpy
from bpy.props import StringProperty

from . import runtime
from .ui_utils import wrapped_lines


def _on_binary_changed(self, context):
    runtime.on_preferences_changed()


class LoreForBlenderPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    lore_binary: StringProperty(
        name="Lore Executable",
        description=(
            "Path to the lore executable. Leave empty to use the lore command "
            "found on PATH"
        ),
        subtype="FILE_PATH",
        default="",
        update=_on_binary_changed,
    )

    def draw(self, context):
        layout = self.layout

        layout.prop(self, "lore_binary")
        row = layout.row(align=True)
        use_path = row.row(align=True)
        use_path.enabled = bool(self.lore_binary)
        use_path.operator("lore.use_path", icon="LOOP_BACK")
        row.operator("lore.test_cli", icon="PLAY")

        resolution = runtime.get_resolution()
        if not resolution.ok:
            box = layout.box()
            box.alert = True
            heading = (
                "The configured Lore executable cannot be used."
                if resolution.source == "preference"
                else "Lore CLI was not found."
            )
            icon = "ERROR" if resolution.source == "preference" else "INFO"
            for index, line in enumerate(wrapped_lines(heading, width=78)):
                row = box.row()
                row.alert = True
                row.label(text=line, icon=icon if index == 0 else "NONE")
            for line in wrapped_lines(resolution.error or "", width=78):
                row = box.row()
                row.alert = True
                row.label(text=line)
            layout.label(
                text="Install Lore, add lore to PATH, or select the executable above.",
                icon="INFO",
            )
        else:
            box = layout.box()
            row = box.row()
            row.label(text="Resolved executable:", icon="CHECKMARK")
            for line in wrapped_lines(resolution.path or "", width=78):
                row = box.row()
                row.label(text="  " + line)

            health = runtime.get_health()
            if health.state == "ready":
                row = box.row()
                row.label(text="Version:", icon="INFO")
                row.label(text=health.version)
            elif health.state == "checking":
                box.row().label(text="Checking the Lore CLI...", icon="INFO")
            elif health.state == "error":
                box.row().label(text="The Lore CLI failed its test.", icon="ERROR")
                for line in wrapped_lines(health.message, width=78):
                    row = box.row()
                    row.alert = True
                    row.label(text=line)
                for line in wrapped_lines(health.detail, width=78, max_lines=4):
                    row = box.row()
                    row.alert = True
                    row.label(text=line)

        layout.separator()
        info = (
            "Leave the path empty to use lore from PATH. The add-on hands commands to "
            "the installed Lore CLI unchanged and inherits Blender's environment, so "
            "Lore's own authentication and background-service settings still apply. "
            "The add-on does not start or stop the Lore service."
        )
        for index, line in enumerate(wrapped_lines(info, width=78, max_lines=6)):
            layout.label(text=line, icon="INFO" if index == 0 else "NONE")


classes = (LoreForBlenderPreferences,)
