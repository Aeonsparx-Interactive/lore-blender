"""The only module that knows how to find and invoke the Lore CLI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .errors import LoreError, OperationCancelled
from .i18n import iface_

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True)
class ExecutableResolution:
    """Where the Lore executable came from and whether it is usable."""

    configured: str
    path: str | None
    source: str
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.path is not None and self.error is None


def _clean_configured_path(value: str) -> str:
    value = (value or "").strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def resolve_executable(override: str) -> ExecutableResolution:
    """Resolve the CLI path.

    An explicit preference is authoritative: if it is wrong we report that
    instead of silently falling back to PATH.  With no preference, ``lore``
    must be on PATH.  We never consult a service or download a binary.
    """

    configured = (override or "").strip()
    if configured:
        raw = _clean_configured_path(configured)
        expanded = os.path.expandvars(os.path.expanduser(raw))
        candidate = Path(expanded)
        if not candidate.is_absolute():
            return ExecutableResolution(
                configured=configured,
                path=None,
                source="preference",
                error=iface_("The configured Lore executable must be an absolute path."),
            )
        if not candidate.is_file():
            return ExecutableResolution(
                configured=configured,
                path=None,
                source="preference",
                error=iface_(
                    "The configured Lore executable does not exist or is not a file."
                ),
            )
        if os.name != "nt" and not os.access(candidate, os.X_OK):
            return ExecutableResolution(
                configured=configured,
                path=None,
                source="preference",
                error=iface_("The configured Lore executable is not executable."),
            )
        return ExecutableResolution(
            configured=configured,
            path=str(candidate),
            source="preference",
        )

    found = shutil.which("lore")
    if not found:
        return ExecutableResolution(
            configured="",
            path=None,
            source="path",
            error=iface_(
                "Lore CLI was not found. Install Lore and make it available on PATH, "
                "or choose the lore executable below."
            ),
        )
    return ExecutableResolution(configured="", path=found, source="path")


def _environment(env: Mapping[str, str] | None) -> dict[str, str] | None:
    # Returning None makes subprocess inherit the complete environment.  That
    # is deliberate: it preserves Lore's own service, authentication and
    # socket settings.  Callers should not build a reduced environment.
    return None if env is None else dict(env)


def lore_argv(
    executable: str,
    args: Sequence[str],
    *,
    local: bool = False,
    json_mode: bool = True,
) -> list[str]:
    """Build a Lore command line with the addon's common global flags."""

    argv = [executable]
    if json_mode:
        argv.extend(["--json", "--non-interactive", "--no-block"])
    if local:
        argv.append("--local")
    argv.extend(args)
    return argv


@dataclass
class CommandResult:
    """Captured output of one Lore invocation."""

    argv: tuple[str, ...]
    returncode: int
    stdout: str
    stderr: str
    events: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    parse_errors: tuple[str, ...] = field(default_factory=tuple)
    timed_out: bool = False
    cancelled: bool = False

    @property
    def complete(self) -> dict[str, Any] | None:
        for event in reversed(self.events):
            if event.get("tagName") == "complete":
                return event
        return None

    @property
    def complete_data(self) -> dict[str, Any]:
        event = self.complete
        if event and isinstance(event.get("data"), dict):
            return event["data"]
        return {}

    @property
    def status_code(self) -> int | None:
        value = self.complete_data.get("status")
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @property
    def successful(self) -> bool:
        if self.cancelled or self.timed_out:
            return False
        if self.complete is not None:
            return self.returncode == 0 and self.status_code == 0
        return self.returncode == 0

    def events_named(self, tag_name: str) -> list[dict[str, Any]]:
        return [event for event in self.events if event.get("tagName") == tag_name]

    def first_error_message(self) -> str:
        error = self.complete_data.get("error")
        if isinstance(error, dict):
            message = str(error.get("message") or "").strip()
            if message:
                return message

        for event in reversed(self.events):
            if event.get("tagName") != "log":
                continue
            data = event.get("data")
            if not isinstance(data, dict):
                continue
            level = str(data.get("level") or "").lower()
            if level in {"error", "err", "fatal"}:
                message = str(data.get("message") or "").strip()
                if message:
                    return message

        for text in (self.stderr, self.stdout):
            for line in reversed(text.splitlines()):
                line = line.strip()
                if line and not line.startswith("{"):
                    return line
        return (self.stderr or self.stdout).strip()

    def error_code(self) -> int | None:
        error = self.complete_data.get("error")
        if isinstance(error, dict):
            try:
                return int(error.get("errorCode"))
            except (TypeError, ValueError):
                pass
        if self.status_code:
            return self.status_code
        return self.returncode or None


def parse_json_lines(text: str) -> tuple[tuple[dict[str, Any], ...], tuple[str, ...]]:
    """Parse NDJSON emitted by ``lore --json`` and ignore unrelated lines."""

    events: list[dict[str, Any]] = []
    parse_errors: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            parse_errors.append(line)
            continue
        if isinstance(value, dict) and isinstance(value.get("tagName"), str):
            events.append(value)
        elif isinstance(value, dict) and "error" in value:
            parse_errors.append(str(value.get("error")))
        else:
            parse_errors.append(line)
    return tuple(events), tuple(parse_errors)


def _parse_event_line(line: str) -> dict[str, Any] | None:
    """Return one NDJSON event from a stdout line, or ``None`` for noise."""

    stripped = line.strip()
    if not stripped:
        return None
    try:
        value = json.loads(stripped)
    except json.JSONDecodeError:
        return None
    if isinstance(value, dict) and isinstance(value.get("tagName"), str):
        return value
    return None


def _run_lore_streaming(
    argv: list[str],
    *,
    cwd: str | os.PathLike[str],
    env: Mapping[str, str] | None,
    timeout: float | None,
    on_event: Callable[[dict[str, Any]], None],
    cancel_event: threading.Event | None = None,
) -> CommandResult:
    """Run one Lore command and report each NDJSON event as it arrives."""

    if cancel_event is not None and cancel_event.is_set():
        return CommandResult(
            argv=tuple(argv),
            returncode=-1,
            stdout="",
            stderr="",
            cancelled=True,
        )

    try:
        options: dict[str, Any] = {
            "cwd": os.fspath(cwd),
            "env": _environment(env),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "shell": False,
        }
        if os.name == "nt":
            options["creationflags"] = CREATE_NO_WINDOW
        process = subprocess.Popen(argv, **options)
    except OSError as exc:
        return CommandResult(
            argv=tuple(argv),
            returncode=-1,
            stdout="",
            stderr=str(exc),
        )

    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    cancel_triggered = threading.Event()
    stop_watcher = threading.Event()
    watcher: threading.Thread | None = None

    if cancel_event is not None:

        def watch_cancel() -> None:
            while not stop_watcher.is_set():
                if cancel_event.is_set():
                    cancel_triggered.set()
                    try:
                        process.kill()
                    except OSError:
                        pass
                    return
                if stop_watcher.wait(0.05):
                    return

        watcher = threading.Thread(
            target=watch_cancel,
            name="lore-cancel",
            daemon=True,
        )
        watcher.start()

    def read_stderr() -> None:
        try:
            if process.stderr is not None:
                stderr_chunks.append(process.stderr.read())
        except (OSError, ValueError):
            pass

    stderr_thread = threading.Thread(
        target=read_stderr,
        name="lore-stderr",
        daemon=True,
    )
    stderr_thread.start()
    timed_out = False
    os_error: OSError | None = None
    try:
        if process.stdout is None:
            raise OSError("The Lore process did not provide an output stream.")
        for line in process.stdout:
            stdout_chunks.append(line)
            event = _parse_event_line(line)
            if event is not None:
                try:
                    on_event(event)
                except Exception:  # noqa: BLE001 - progress must not abort Lore
                    pass
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        try:
            process.kill()
        except OSError:
            pass
        process.wait()
    except OSError as exc:
        os_error = exc
        try:
            process.kill()
        except OSError:
            pass
        try:
            process.wait()
        except OSError:
            pass
    finally:
        stop_watcher.set()
        try:
            if process.stdout is not None:
                process.stdout.close()
        except OSError:
            pass
    if watcher is not None:
        watcher.join(timeout=1.0)
    stderr_thread.join(timeout=1.0)
    try:
        if process.stderr is not None:
            process.stderr.close()
    except OSError:
        pass
    stdout = "".join(stdout_chunks)
    stderr = "".join(stderr_chunks)
    if cancel_triggered.is_set():
        events, parse_errors = parse_json_lines(stdout)
        return CommandResult(
            argv=tuple(argv),
            returncode=process.returncode if process.returncode is not None else -1,
            stdout=stdout,
            stderr=stderr,
            events=events,
            parse_errors=parse_errors,
            cancelled=True,
        )
    if os_error is not None:
        return CommandResult(
            argv=tuple(argv),
            returncode=-1,
            stdout=stdout,
            stderr=stderr or str(os_error),
        )
    if timed_out:
        return CommandResult(
            argv=tuple(argv),
            returncode=-1,
            stdout=stdout,
            stderr=stderr,
            timed_out=True,
        )
    events, parse_errors = parse_json_lines(stdout)
    return CommandResult(
        argv=tuple(argv),
        returncode=process.returncode if process.returncode is not None else -1,
        stdout=stdout,
        stderr=stderr,
        events=events,
        parse_errors=parse_errors,
    )


def run_lore(
    executable: str,
    args: Sequence[str],
    *,
    cwd: str | os.PathLike[str],
    local: bool = False,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
    json_mode: bool = True,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> CommandResult:
    """Run one Lore command and capture its structured output.

    Subprocesses are never routed through a shell.  A timeout is only used for
    bounded, read-only probes; working-tree mutations have no timeout because
    killing their client can hide an operation that Lore already started.

    When ``on_event`` is given, stdout is read line by line and each parsed
    NDJSON event is passed to the callback as soon as it arrives, so callers
    can report live progress while the command is still running.  When
    ``cancel_event`` is set while the process is running, the process is
    terminated and the result is marked ``cancelled``.
    """

    argv = lore_argv(executable, args, local=local, json_mode=json_mode)
    if on_event is not None or cancel_event is not None:
        return _run_lore_streaming(
            argv,
            cwd=cwd,
            env=env,
            timeout=timeout,
            on_event=on_event if on_event is not None else (lambda event: None),
            cancel_event=cancel_event,
        )
    try:
        options: dict[str, Any] = {
            "cwd": os.fspath(cwd),
            "env": _environment(env),
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "shell": False,
        }
        if os.name == "nt":
            options["creationflags"] = CREATE_NO_WINDOW
        completed = subprocess.run(argv, **options)
    except subprocess.TimeoutExpired:
        return CommandResult(
            argv=tuple(argv),
            returncode=-1,
            stdout="",
            stderr="",
            timed_out=True,
        )
    except OSError as exc:
        return CommandResult(
            argv=tuple(argv),
            returncode=-1,
            stdout="",
            stderr=str(exc),
        )

    events, parse_errors = parse_json_lines(completed.stdout)
    return CommandResult(
        argv=tuple(argv),
        returncode=completed.returncode,
        stdout=completed.stdout,
        stderr=completed.stderr,
        events=events,
        parse_errors=parse_errors,
    )


def _service_or_busy_message(message: str, code: int | None) -> str:
    lowered = message.lower()
    if code == 32 or "lore service unavailable" in lowered:
        return iface_(
            "Lore service is unavailable. Start or restart the configured Lore service, "
            "or turn off automatic service use in Lore."
        )
    if code == 55 or "another command or process" in lowered:
        return iface_("Lore is busy with another command. Wait a moment and try again.")
    return ""


def raise_on_failure(result: CommandResult, summary: str) -> None:
    """Translate a failed invocation into a user-facing ``LoreError``."""

    if result.cancelled:
        raise OperationCancelled(
            iface_("{action} was cancelled.").format(action=iface_(summary))
        )
    if result.successful:
        return
    if result.timed_out:
        raise LoreError(
            iface_("{action} timed out.").format(action=iface_(summary)),
            iface_("Lore did not answer in time."),
        )

    message = result.first_error_message()
    code = result.error_code()

    mapped = _service_or_busy_message(message, code)
    if mapped:
        raise LoreError(mapped, message, code=code)
    if code == 89 or "repository not found" in message.lower():
        raise LoreError(
            iface_("This file is not inside a Lore workspace."),
            message,
            code=code,
        )

    raise LoreError(iface_(summary), message, code=code)


def probe_version(executable: str, *, timeout: float = 10.0) -> str:
    """Check that ``executable`` responds like a Lore CLI and return its version."""

    try:
        options: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "shell": False,
        }
        if os.name == "nt":
            options["creationflags"] = CREATE_NO_WINDOW
        completed = subprocess.run([executable, "--version"], **options)
    except subprocess.TimeoutExpired as exc:
        raise LoreError(
            iface_("Lore did not respond to the version check."),
            str(exc),
        ) from exc
    except OSError as exc:
        raise LoreError(
            iface_("The configured Lore executable could not be started."),
            str(exc),
        ) from exc

    output = (completed.stdout or completed.stderr or "").strip()
    first_line = output.splitlines()[0].strip() if output else ""
    if completed.returncode != 0:
        raise LoreError(
            iface_("The configured Lore executable did not run correctly."),
            output
            or iface_("Process exited with code {code}.").format(
                code=completed.returncode
            ),
        )
    if not first_line.lower().startswith("lore"):
        raise LoreError(
            iface_("The configured file does not look like the Lore CLI."),
            output or iface_("No version output was returned."),
        )
    return first_line
