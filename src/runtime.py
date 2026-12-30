"""Runtime state, background queries and mutation serialization for the UI."""

from __future__ import annotations

import queue
import threading
import traceback
from dataclasses import dataclass
from typing import Any, Callable

import bpy

from . import blendiff_support
from .core import cli, workflows
from .core.errors import LoreError
from .core.i18n import iface_
from .core.models import BranchEntry
from .core.workflows import RefreshBundle

_PACKAGE = __package__
_PUMP_INTERVAL = 0.1


@dataclass(frozen=True)
class CliHealth:
    state: str = "unknown"  # unknown | checking | ready | missing | error
    version: str = ""
    message: str = ""
    detail: str = ""
    path: str = ""


@dataclass(frozen=True)
class Notice:
    message: str
    detail: str = ""
    is_error: bool = False


@dataclass
class _ReadTask:
    key: str
    generation: int
    label: str
    func: Callable[[], Any]
    on_success: Callable[[Any], None]
    on_error: Callable[[BaseException], None]


_enabled = False

_resolution_key: str | None = None
_resolution: cli.ExecutableResolution | None = None
_health = CliHealth()

_bundle: tuple[str, RefreshBundle] | None = None
_status_error: str | None = None
_notice: Notice | None = None

_mutation_busy = False
_mutation_label = ""
_mutation_progress: float | None = None
_mutation_cancel: Callable[[], None] | None = None

_read_current: _ReadTask | None = None
_read_pending: dict[str, _ReadTask] = {}
_read_done: queue.Queue[tuple[_ReadTask, bool, Any]] = queue.Queue()
_read_generation: dict[str, int] = {"status": 0, "health": 0}


# ---------------------------------------------------------------------------
# Preferences / executable resolution


def _read_binary_override() -> str:
    try:
        addon = bpy.context.preferences.addons.get(_PACKAGE)
        if addon is None:
            return ""
        prefs = addon.preferences
        return str(getattr(prefs, "lore_binary", "") or "")
    except (AttributeError, KeyError, RuntimeError):
        return ""


def get_resolution(*, force: bool = False) -> cli.ExecutableResolution:
    global _resolution_key, _resolution
    override = _read_binary_override()
    if force or _resolution is None or _resolution_key != override:
        _resolution_key = override
        _resolution = cli.resolve_executable(override)
    return _resolution


def get_health() -> CliHealth:
    return _health


def _set_health(health: CliHealth) -> None:
    global _health
    _health = health
    tag_redraw()


# ---------------------------------------------------------------------------
# UI state helpers


def current_bundle() -> RefreshBundle | None:
    if _bundle is None:
        return None
    file_path, bundle = _bundle
    if file_path != bpy.data.filepath:
        return None
    return bundle


def current_status_error() -> str | None:
    return _status_error


def current_notice() -> Notice | None:
    return _notice


def set_notice(message: str, detail: str = "", *, is_error: bool = False) -> None:
    global _notice
    _notice = Notice(message=message, detail=detail, is_error=is_error)
    tag_redraw()


def clear_notice() -> None:
    global _notice
    _notice = None
    tag_redraw()


def error_summary(exc: BaseException) -> tuple[str, str]:
    if isinstance(exc, LoreError):
        return exc.summary, exc.detail
    traceback.print_exception(type(exc), exc, exc.__traceback__)
    return iface_("The operation failed unexpectedly."), f"{type(exc).__name__}: {exc}"


def has_work() -> bool:
    return _mutation_busy or _read_current is not None or bool(_read_pending)


def mutation_active() -> bool:
    return _mutation_busy


def mutation_progress() -> float | None:
    """Fraction in ``0..1`` when the active mutation reports progress."""

    return _mutation_progress


def set_mutation_progress(value: float) -> None:
    global _mutation_progress
    if not _mutation_busy:
        return
    try:
        fraction = float(value)
    except (TypeError, ValueError):
        return
    if fraction != fraction:
        return
    fraction = min(max(fraction, 0.0), 1.0)
    if _mutation_progress == fraction:
        return
    _mutation_progress = fraction
    tag_redraw()


def set_mutation_cancel(callback: Callable[[], None] | None) -> None:
    """Register how the active mutation can be cancelled."""

    global _mutation_cancel
    _mutation_cancel = callback if _mutation_busy else None
    tag_redraw()


def can_cancel_mutation() -> bool:
    return _mutation_busy and _mutation_cancel is not None


def request_cancel_mutation() -> bool:
    """Ask the active mutation to stop; returns whether a request was made."""

    global _mutation_cancel
    if not _mutation_busy or _mutation_cancel is None:
        return False
    callback = _mutation_cancel
    _mutation_cancel = None
    tag_redraw()
    try:
        callback()
    except Exception:  # noqa: BLE001 - a cancel hook must not break the UI
        return False
    return True


def busy_label() -> str | None:
    if _mutation_busy:
        return iface_(_mutation_label or "Working")
    if _read_current is not None:
        return iface_(_read_current.label)
    if _read_pending:
        return iface_(next(iter(_read_pending.values())).label)
    return None


def status_is_loading() -> bool:
    if _read_current is not None and _read_current.key == "status":
        return True
    return "status" in _read_pending


def tag_redraw() -> None:
    try:
        window_manager = bpy.context.window_manager
        if window_manager is None:
            return
        for window in window_manager.windows:
            screen = window.screen
            if screen is None:
                continue
            for area in screen.areas:
                area.tag_redraw()
    except (AttributeError, RuntimeError):
        pass


# ---------------------------------------------------------------------------
# Read-only (non-modal) background jobs


def _start_next_read() -> None:
    global _read_current
    if not _enabled or _mutation_busy or _read_current is not None:
        return
    while _read_pending:
        task_key = next(iter(_read_pending))
        task = _read_pending.pop(task_key)
        if task.generation != _read_generation.get(task.key):
            continue

        _read_current = task
        done_queue = _read_done

        def worker(task: _ReadTask = task, done_queue: queue.Queue = done_queue) -> None:
            try:
                value = task.func()
                done_queue.put((task, True, value))
            except BaseException as exc:  # noqa: BLE001 - barrier before main thread
                done_queue.put((task, False, exc))

        threading.Thread(
            target=worker,
            name=f"lore-read-{task.key}",
            daemon=True,
        ).start()
        tag_redraw()
        return


def _submit_read(task: _ReadTask) -> None:
    _read_pending[task.key] = task
    _start_next_read()


def _pump() -> float:
    global _read_current
    if not _enabled:
        return _PUMP_INTERVAL

    try:
        try:
            while True:
                task, succeeded, value = _read_done.get_nowait()
                if task is not _read_current:
                    continue
                _read_current = None
                try:
                    if succeeded:
                        task.on_success(value)
                    else:
                        task.on_error(value)
                except Exception:  # noqa: BLE001 - keep the UI timer alive
                    traceback.print_exc()
        except queue.Empty:
            pass
    except Exception:  # noqa: BLE001 - a background timer must never die
        traceback.print_exc()

    try:
        _start_next_read()
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    return _PUMP_INTERVAL


def _on_status_success(generation: int, expected_path: str, bundle: RefreshBundle) -> None:
    if generation != _read_generation["status"]:
        return
    if bpy.data.filepath != expected_path:
        return
    global _bundle, _status_error
    _bundle = (expected_path, bundle)
    _status_error = None
    tag_redraw()


def _on_status_error(generation: int, expected_path: str, exc: BaseException) -> None:
    if generation != _read_generation["status"]:
        return
    if bpy.data.filepath != expected_path:
        return
    global _bundle, _status_error
    _bundle = None
    summary, detail = error_summary(exc)
    _status_error = summary if not detail else f"{summary}\n{detail}"
    tag_redraw()


def request_refresh() -> None:
    """Request a coalesced refresh of file status and local branches."""

    if not _enabled:
        return
    _read_generation["status"] += 1
    generation = _read_generation["status"]
    file_path = bpy.data.filepath
    if not file_path:
        global _bundle, _status_error
        _bundle = None
        _status_error = None
        tag_redraw()
        return

    resolution = get_resolution()
    if not resolution.ok:
        _bundle = None
        _status_error = resolution.error
        tag_redraw()
        return

    include_revisions = blendiff_support.get_support().ready

    def on_success(bundle: RefreshBundle, *, task_generation: int = generation, expected: str = file_path) -> None:
        _on_status_success(task_generation, expected, bundle)

    def on_error(exc: BaseException, *, task_generation: int = generation, expected: str = file_path) -> None:
        _on_status_error(task_generation, expected, exc)

    _submit_read(
        _ReadTask(
            key="status",
            generation=generation,
            label=workflows.status_action(),
            func=lambda executable=resolution.path, path=file_path, with_revisions=include_revisions: workflows.refresh_status(
                executable,
                path,
                include_revisions=with_revisions,
            ),
            on_success=on_success,
            on_error=on_error,
        )
    )


def _on_health_success(generation: int, expected_path: str, version: str) -> None:
    if generation != _read_generation["health"]:
        return
    if get_resolution().path != expected_path:
        return
    _set_health(
        CliHealth(
            state="ready",
            version=version,
            path=expected_path,
        )
    )


def _on_health_error(generation: int, expected_path: str, exc: BaseException) -> None:
    if generation != _read_generation["health"]:
        return
    if get_resolution().path != expected_path:
        return
    summary, detail = error_summary(exc)
    _set_health(
        CliHealth(
            state="error",
            message=summary,
            detail=detail,
            path=expected_path,
        )
    )


def request_cli_health() -> None:
    """Probe the resolved executable in the background and cache its version."""

    if not _enabled:
        return
    _read_generation["health"] += 1
    generation = _read_generation["health"]
    resolution = get_resolution(force=True)

    if not resolution.ok:
        _read_pending.pop("health", None)
        _set_health(
            CliHealth(
                state="missing",
                message=resolution.error or iface_("Lore CLI was not found."),
                path="",
            )
        )
        return

    path = resolution.path
    assert path is not None
    _set_health(CliHealth(state="checking", path=path))

    def on_success(version: str, *, task_generation: int = generation, expected: str = path) -> None:
        _on_health_success(task_generation, expected, version)

    def on_error(exc: BaseException, *, task_generation: int = generation, expected: str = path) -> None:
        _on_health_error(task_generation, expected, exc)

    _submit_read(
        _ReadTask(
            key="health",
            generation=generation,
            label=iface_("Checking the Lore CLI"),
            func=lambda executable=path: cli.probe_version(executable),
            on_success=on_success,
            on_error=on_error,
        )
    )


# ---------------------------------------------------------------------------
# Mutations and lifecycle


def begin_mutation(label: str) -> bool:
    """Reserve the one mutation slot or explain why it is unavailable."""

    global _mutation_busy, _mutation_label, _mutation_progress, _mutation_cancel
    if _mutation_busy or _read_current is not None or _read_pending:
        return False
    _mutation_busy = True
    _mutation_label = label
    _mutation_progress = None
    _mutation_cancel = None
    tag_redraw()
    return True


def end_mutation() -> None:
    global _mutation_busy, _mutation_label, _mutation_progress, _mutation_cancel
    if _mutation_busy:
        _mutation_busy = False
        _mutation_label = ""
        _mutation_progress = None
        _mutation_cancel = None
        tag_redraw()


def mutation_block_reason() -> str:
    if _mutation_busy:
        return iface_("A Lore operation is already in progress.")
    if _read_current is not None or _read_pending:
        return iface_(
            "Lore is still reading status or checking the CLI. Try again in a moment."
        )
    return ""


def on_preferences_changed() -> None:
    global _resolution_key, _resolution
    _resolution_key = None
    _resolution = None
    global _health
    _health = CliHealth()
    if not _enabled:
        return
    request_cli_health()
    request_refresh()


def enable() -> None:
    global _enabled, _read_current, _read_done, _notice, _health
    global _resolution, _resolution_key, _bundle, _status_error
    global _mutation_busy, _mutation_label, _mutation_progress, _mutation_cancel
    _enabled = True
    _read_current = None
    _read_pending.clear()
    _read_done = queue.Queue()
    _notice = None
    _health = CliHealth(state="unknown")
    _resolution = None
    _resolution_key = None
    _bundle = None
    _status_error = None
    _mutation_busy = False
    _mutation_label = ""
    _mutation_progress = None
    _mutation_cancel = None

    if not bpy.app.timers.is_registered(_pump):
        bpy.app.timers.register(_pump, first_interval=_PUMP_INTERVAL, persistent=True)

    # Do not touch bpy.data or preferences here.  Blender can call register()
    # while the extension installer is running, where bpy.data is a restricted
    # proxy.  The package's startup timer makes the first requests once normal
    # file access is available.


def disable() -> None:
    global _enabled, _read_current, _mutation_busy, _mutation_label
    global _mutation_progress, _mutation_cancel
    _enabled = False
    try:
        if bpy.app.timers.is_registered(_pump):
            bpy.app.timers.unregister(_pump)
    except (RuntimeError, ValueError):
        pass
    _read_pending.clear()
    _read_current = None
    _mutation_busy = False
    _mutation_label = ""
    _mutation_progress = None
    _mutation_cancel = None
    tag_redraw()


def branches_for_picker() -> tuple[BranchEntry, ...]:
    bundle = current_bundle()
    if bundle is None:
        return ()
    return bundle.branches
