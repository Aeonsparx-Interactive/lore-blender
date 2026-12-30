"""Translation helpers for user-facing text.

Core modules stay importable without Blender: when ``bpy`` is unavailable
(for example in system-Python unit tests), the helpers return the English
message unchanged.  The short function names are the ones Blender's i18n
message extraction tool understands.
"""

from __future__ import annotations

from typing import Callable

_TRANSLATORS: tuple[Callable[..., str], ...] | None = None


def _load_translators():
    global _TRANSLATORS
    if _TRANSLATORS is None:
        try:
            from bpy.app.translations import (
                pgettext_iface,
                pgettext_rpt,
                pgettext_tip,
            )
        except Exception:  # noqa: BLE001 - running outside Blender
            _TRANSLATORS = ()
        else:
            _TRANSLATORS = (pgettext_iface, pgettext_rpt, pgettext_tip)
    return _TRANSLATORS


def _translate(kind: int, msgid: str, msgctxt: str | None = None) -> str:
    translators = _load_translators()
    if not translators:
        return msgid
    translator = translators[kind]
    if msgctxt is None:
        return translator(msgid)
    return translator(msgid, msgctxt)


def iface_(msgid: str, msgctxt: str | None = None) -> str:
    """Translate interface text (labels, notices, panel messages)."""

    return _translate(0, msgid, msgctxt)


def rpt_(msgid: str, msgctxt: str | None = None) -> str:
    """Translate operator report text."""

    return _translate(1, msgid, msgctxt)


def tip_(msgid: str, msgctxt: str | None = None) -> str:
    """Translate tooltip text."""

    return _translate(2, msgid, msgctxt)
