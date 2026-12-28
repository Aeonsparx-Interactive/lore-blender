"""Small drawing helpers shared by panels and preferences."""

from __future__ import annotations

import textwrap


def wrapped_lines(text: str, width: int = 78, *, max_lines: int = 8) -> list[str]:
    """Wrap arbitrary text into lines Blender's labels can draw."""

    if not text:
        return []
    lines: list[str] = []
    for raw_line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if not raw_line.strip():
            continue
        wrapped = textwrap.wrap(
            raw_line,
            width=width,
            break_long_words=True,
            break_on_hyphens=False,
        ) or [raw_line]
        lines.extend(wrapped)
        if len(lines) >= max_lines:
            break
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1].rstrip(" .") + " ..."
    elif len(lines) == max_lines and len(" ".join(lines)) < len(" ".join(text.split())):
        lines[-1] = lines[-1].rstrip(" .") + " ..."
    return lines


def draw_wrapped(
    layout,
    text: str,
    *,
    width: int = 78,
    icon: str = "NONE",
    alert: bool = False,
    max_lines: int = 8,
) -> None:
    """Draw a wrapped block of labels, optionally with an alert style."""

    lines = wrapped_lines(text, width=width, max_lines=max_lines)
    if not lines:
        return
    box = layout
    if alert:
        box = layout.box()
    for index, line in enumerate(lines):
        row = box.row()
        if alert:
            row.alert = True
        row.label(text=line, icon=icon if index == 0 else "NONE")


def shorten_middle(text: str, limit: int = 42) -> str:
    if len(text) <= limit:
        return text
    keep = max(limit - 3, 4)
    left = max(keep // 2, 2)
    right = max(keep - left, 2)
    return f"{text[:left]}...{text[-right:]}"
