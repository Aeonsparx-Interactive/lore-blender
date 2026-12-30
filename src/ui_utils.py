"""Text measurement, wrapping and drawing helpers shared by the UI modules.

Wrapping is measured with ``blf.dimensions`` instead of a fixed character
count, so it follows the current region width, UI scale and font size across
DPI settings.  Explicit newlines and blank lines are preserved.
"""

from __future__ import annotations

from typing import Callable

try:
    import blf
except ImportError:  # pragma: no cover - plain Python tests / tooling
    blf = None

DEFAULT_FONT_SIZE = 11.0
DEFAULT_PADDING_PX = 36.0
DEFAULT_LINE_SCALE_Y = 0.78
_ELLIPSIS = "..."

Measure = Callable[[str], float]


def _char_width_fallback(font_size: float) -> float:
    # Rough average glyph width when blf is unavailable.
    return max(font_size * 0.55, 1.0)


def text_width_px(text: str, font_id: int = 0, font_size: float = DEFAULT_FONT_SIZE) -> float:
    """Measure rendered text width in pixels (Blender 4.0+ 2-arg ``blf.size``)."""

    if not text:
        return 0.0
    if blf is not None:
        try:
            blf.size(font_id, font_size)
            width, _ = blf.dimensions(font_id, text)
            return float(width)
        except Exception:  # noqa: BLE001 - fall back outside a UI context
            pass
    return len(text) * _char_width_fallback(font_size)


def wrap_text(text: str, max_width: float, measure: Measure) -> list[str]:
    """Wrap ``text`` into lines no wider than ``max_width``.

    Every explicit newline starts a new paragraph, and blank paragraphs are
    kept as empty lines so callers can preserve paragraph spacing.  Words
    wider than the available width are hard-broken by character.
    """

    if not text:
        return []

    max_width = max(1.0, float(max_width))
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    paragraphs = normalized.splitlines() or [""]
    lines: list[str] = []

    for paragraph in paragraphs:
        if not paragraph.strip():
            lines.append("")
            continue

        indent_len = len(paragraph) - len(paragraph.lstrip(" "))
        indent = paragraph[:indent_len]
        content = paragraph[indent_len:].strip()
        indent_width = measure(indent) if indent else 0.0
        available = max_width - indent_width
        if available <= measure("MM"):
            # The indent itself leaves no usable room; drop it rather than
            # producing one character per line.
            indent = ""
            available = max_width
        if not content:
            lines.append(indent.rstrip())
            continue

        current = ""
        for word in content.split(" "):
            if not word:
                continue
            candidate = word if not current else f"{current} {word}"
            rendered = f"{indent}{candidate}"
            if measure(rendered) <= max_width:
                current = candidate
                continue

            if current:
                lines.append(f"{indent}{current}")
                current = ""

            if measure(f"{indent}{word}") > max_width:
                chunk = ""
                for ch in word:
                    test = f"{chunk}{ch}"
                    if not chunk or measure(f"{indent}{test}") <= max_width:
                        chunk = test
                    else:
                        lines.append(f"{indent}{chunk}")
                        chunk = ch
                current = chunk
            else:
                current = word

        if current:
            lines.append(f"{indent}{current}")

    return lines


def wrap_ui_text(
    text: str,
    region_width: float,
    ui_scale: float = 1.0,
    font_size: float = DEFAULT_FONT_SIZE,
    padding_px: float = DEFAULT_PADDING_PX,
    font_id: int = 0,
) -> list[str]:
    """Wrap text into lines that fit inside a Blender ``UILayout`` region.

    ``region_width`` is in physical pixels; both the padding and the measured
    font size are scaled by ``ui_scale`` so the result stays correct at small
    and large DPI / resolution scales.
    """

    scale = max(float(ui_scale or 1.0), 0.01)
    max_width = max(16.0, float(region_width) - float(padding_px) * scale)
    scaled_size = float(font_size) * scale

    def measure(value: str) -> float:
        return text_width_px(value, font_id=font_id, font_size=scaled_size)

    return wrap_text(text, max_width, measure)


def ellipsize_middle(text: str, max_width: float, measure: Measure) -> str:
    """Shrink ``text`` on both sides until it fits within ``max_width``."""

    if not text or measure(text) <= max_width:
        return text
    if max_width <= 0:
        return ""
    if measure(_ELLIPSIS) > max_width:
        return _ELLIPSIS

    low, high = 0, len(text)
    while low < high:
        kept = (low + high + 1) // 2
        left_count = (kept + 1) // 2
        right_count = kept // 2
        candidate = (
            text[:left_count]
            + _ELLIPSIS
            + (text[len(text) - right_count:] if right_count else "")
        )
        if measure(candidate) <= max_width:
            low = kept
        else:
            high = kept - 1

    left_count = (low + 1) // 2
    right_count = low // 2
    return (
        text[:left_count]
        + _ELLIPSIS
        + (text[len(text) - right_count:] if right_count else "")
    )


def _ui_scale(context) -> float:
    try:
        return max(float(context.preferences.view.ui_scale), 0.01)
    except (AttributeError, TypeError, ValueError):
        return 1.0


def region_width_px(context, fallback: float = 200.0) -> float:
    """Best-effort pixel width of the region currently being drawn.

    ``fallback`` is expressed in Blender UI units and scaled by the current
    UI scale.  It is used by popups and dialogs, whose draw context has no
    region attached.
    """

    region = getattr(context, "region", None)
    try:
        width = float(getattr(region, "width", 0.0) or 0.0)
    except (TypeError, ValueError):
        width = 0.0
    if width <= 1.0:
        return float(fallback) * _ui_scale(context)
    return width


def shorten_middle_ui(
    text: str,
    context,
    *,
    padding_px: float = DEFAULT_PADDING_PX,
    font_size: float = DEFAULT_FONT_SIZE,
    fallback_width: float = 200.0,
    font_id: int = 0,
) -> str:
    """Middle-ellipsize ``text`` to the current region width in pixels."""

    scale = _ui_scale(context)
    max_width = max(16.0, region_width_px(context, fallback_width) - padding_px * scale)
    scaled_size = font_size * scale
    return ellipsize_middle(
        text,
        max_width,
        lambda value: text_width_px(value, font_id=font_id, font_size=scaled_size),
    )


def draw_wrapped_label(
    layout,
    context,
    text: str,
    *,
    icon: str = "NONE",
    padding_px: float = DEFAULT_PADDING_PX,
    font_size: float = DEFAULT_FONT_SIZE,
    line_scale_y: float = DEFAULT_LINE_SCALE_Y,
    align_compact: bool = True,
    alert: bool = False,
    fallback_width: float = 200.0,
    font_id: int = 0,
) -> list[str]:
    """Emit one or more ``UILayout`` labels wrapped to the region width."""

    lines = wrap_ui_text(
        text,
        region_width_px(context, fallback_width),
        ui_scale=_ui_scale(context),
        font_size=font_size,
        padding_px=padding_px,
        font_id=font_id,
    )
    if not lines:
        return lines

    container = layout.column(align=align_compact)
    if len(lines) > 1:
        container.scale_y = line_scale_y

    icon_pending = icon != "NONE"
    for line in lines:
        row = container.row()
        if alert:
            row.alert = True
        if not line:
            row.label(text="")
            continue
        row_icon = icon if icon_pending else "NONE"
        if icon_pending:
            icon_pending = False
        row.label(text=line, icon=row_icon)
    return lines
