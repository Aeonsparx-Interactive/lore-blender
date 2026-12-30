"""Add-on preferences and Lore CLI diagnostics."""

from __future__ import annotations

import bpy
from bpy.props import StringProperty

from . import runtime
from .core.i18n import iface_
from .ui_utils import draw_wrapped_label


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
                iface_("The configured Lore executable cannot be used.")
                if resolution.source == "preference"
                else iface_("Lore CLI was not found.")
            )
            icon = "ERROR" if resolution.source == "preference" else "INFO"
            draw_wrapped_label(
                box,
                context,
                heading,
                icon=icon,
                alert=True,
            )
            if resolution.error:
                draw_wrapped_label(
                    box,
                    context,
                    resolution.error,
                    alert=True,
                )
            draw_wrapped_label(
                layout,
                context,
                iface_("Install Lore, add Lore to PATH, or select the executable above."),
                icon="INFO",
            )
        else:
            box = layout.box()
            draw_wrapped_label(
                box,
                context,
                iface_("Resolved executable:"),
                icon="CHECKMARK",
                padding_px=44.0,
            )
            if resolution.path:
                draw_wrapped_label(
                    box,
                    context,
                    "  " + resolution.path,
                    padding_px=30.0,
                )

            health = runtime.get_health()
            if health.state == "ready":
                row = box.row()
                row.label(text=iface_("Version:"), icon="INFO")
                row.label(text=health.version)
            elif health.state == "checking":
                draw_wrapped_label(
                    box,
                    context,
                    iface_("Checking the Lore CLI..."),
                    icon="INFO",
                )
            elif health.state == "error":
                draw_wrapped_label(
                    box,
                    context,
                    iface_("The Lore CLI failed its test."),
                    icon="ERROR",
                    alert=True,
                )
                if health.message:
                    draw_wrapped_label(box, context, health.message, alert=True)
                if health.detail:
                    draw_wrapped_label(box, context, health.detail, alert=True)

        layout.separator()
        draw_wrapped_label(
            layout,
            context,
            iface_(
                "Leave the path empty to use lore from PATH. The add-on hands commands "
                "to the installed Lore CLI unchanged and inherits Blender's environment, "
                "so Lore's own authentication and background-service settings still "
                "apply. The add-on does not start or stop the Lore service."
            ),
            icon="INFO",
        )


classes = (LoreForBlenderPreferences,)
