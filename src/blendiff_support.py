"""Optional BlenDiff integration for revision diffing.

BlenDiff is a separate Blender extension.  When a supported version is
enabled, this module:

* detects it and exposes the supported version range,
* captures the current scene with BlenDiff's read-only extractor,
* stamps persistent BlenDiff object identities before an add-on save,
* extracts a Lore revision to a temporary ``.blendiffcache`` file beside the
  working copy and captures it in a background Blender process,
* runs BlenDiff's pure-Python diff engine and writes its HTML report.

The add-on never requires BlenDiff: when it is missing or outside the tested
version range, the diff/revision picker stays disabled.
"""

from __future__ import annotations

import importlib
import json
import os
import subprocess
import tempfile
import traceback
import uuid
from dataclasses import dataclass
from typing import Any

import bpy

from .core import blendiff as blendiff_core, workflows
from .core.cli import CREATE_NO_WINDOW
from .core.errors import LoreError
from .core.i18n import iface_
from .core.models import RevisionEntry

#: BlenDiff modules the integration calls.  Their public names are checked
#: during detection so an incompatible BlenDiff build disables the picker
#: instead of failing halfway through a diff.
_REQUIRED_MODULES: dict[str, tuple[str, ...]] = {
    "extractor.scene_extractor": ("SceneExtractor",),
    "serializer.scene_serializer": ("SceneSerializer",),
    "diff_engine.diff_engine": ("DiffEngine",),
    "export.diff_result": ("diff_to_dict",),
    "export.html_exporter": ("export_to_file",),
    "extractor.identity": ("stamp_scene",),
}


@dataclass(frozen=True)
class SupportInfo:
    """Availability of a usable BlenDiff add-on."""

    state: str  # ready | missing | unsupported | error
    version: str = ""
    module_name: str = ""
    package_dir: str = ""
    message: str = ""

    @property
    def ready(self) -> bool:
        return self.state == "ready"


@dataclass(frozen=True)
class DiffFunctions:
    """BlenDiff callables resolved on the main thread for the worker job."""

    diff_engine_cls: Any
    diff_to_dict: Any
    export_to_file: Any


@dataclass(frozen=True)
class RevisionDiffOutcome:
    """Result of comparing one Lore revision with the current scene."""

    revision_number: int
    revision_short: str
    summary: str
    has_changes: bool
    report_path: str
    warnings: tuple[str, ...] = ()


_cache_key: tuple[str, ...] | None = None
_cache_info: SupportInfo | None = None
_api_cache: dict[str, dict[str, Any]] = {}


def _version_text(value: object) -> str:
    if isinstance(value, str):
        return value.strip().lstrip("vV")
    if isinstance(value, (tuple, list)):
        return ".".join(str(part) for part in value)
    return ""


def _enabled_candidates() -> tuple[str, ...]:
    try:
        addons = bpy.context.preferences.addons
        keys = list(addons.keys())
    except (AttributeError, KeyError, RuntimeError):
        return ()
    names: list[str] = []
    for key in keys:
        name = str(key)
        lowered = name.casefold()
        if lowered == "blendiff" or lowered.endswith(".blendiff"):
            names.append(name)
    # Prefer the extension build over a legacy add-on installation when both
    # happen to be enabled.
    return tuple(
        sorted(
            set(names),
            key=lambda value: (not value.startswith("bl_ext."), value.casefold()),
        )
    )


def _load_api(module_name: str) -> dict[str, Any]:
    cached = _api_cache.get(module_name)
    if cached is not None:
        return cached
    loaded: dict[str, Any] = {}
    for suffix, required_attributes in _REQUIRED_MODULES.items():
        module = importlib.import_module(f"{module_name}.{suffix}")
        for attribute in required_attributes:
            if not hasattr(module, attribute):
                raise RuntimeError(
                    iface_(
                        "BlenDiff module {module} has no {attribute} attribute"
                    ).format(module=suffix, attribute=attribute)
                )
        loaded[suffix] = module
    _api_cache[module_name] = loaded
    return loaded


def _detect(candidates: tuple[str, ...]) -> SupportInfo:
    if not candidates:
        return SupportInfo(
            state="missing",
            message=iface_(
                "BlenDiff is not installed or enabled. Revision diffing requires "
                "BlenDiff {version}."
            ).format(version=blendiff_core.REQUIRED_VERSION_TEXT),
        )

    found_versions: list[str] = []
    errors: list[str] = []
    for module_name in candidates:
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001 - broken third-party add-on
            errors.append(f"{module_name}: {type(exc).__name__}: {exc}")
            continue

        raw_version = getattr(module, "__version__", None)
        if raw_version is None:
            bl_info = getattr(module, "bl_info", None)
            if isinstance(bl_info, dict):
                raw_version = bl_info.get("version")
        version_text = _version_text(raw_version)
        if not blendiff_core.version_satisfies(raw_version):
            found_versions.append(version_text or iface_("unknown version"))
            continue

        module_file = getattr(module, "__file__", "")
        package_dir = os.path.dirname(os.path.abspath(module_file)) if module_file else ""
        if not package_dir or not os.path.isfile(os.path.join(package_dir, "__init__.py")):
            errors.append(
                iface_(
                    "{module}: BlenDiff package directory could not be located"
                ).format(module=module_name)
            )
            continue

        try:
            _load_api(module_name)
        except Exception as exc:  # noqa: BLE001 - incompatible BlenDiff build
            errors.append(f"{module_name} {version_text}: {type(exc).__name__}: {exc}")
            continue

        return SupportInfo(
            state="ready",
            version=version_text,
            module_name=module_name,
            package_dir=package_dir,
            message=iface_("BlenDiff {version} is available.").format(
                version=version_text
            ),
        )

    if found_versions:
        version = found_versions[0]
        return SupportInfo(
            state="unsupported",
            version=version,
            message=iface_(
                "BlenDiff {version} is installed, but this add-on requires "
                "BlenDiff {required}."
            ).format(
                version=version,
                required=blendiff_core.REQUIRED_VERSION_TEXT,
            ),
        )
    detail = "; ".join(errors)
    return SupportInfo(
        state="error",
        message=iface_("BlenDiff could not be loaded. {detail}").format(detail=detail),
    )


def get_support(*, force: bool = False) -> SupportInfo:
    """Return cached BlenDiff availability for the currently enabled add-ons."""

    global _cache_key, _cache_info
    candidates = _enabled_candidates()
    if not force and _cache_info is not None and _cache_key == candidates:
        return _cache_info
    info = _detect(candidates)
    _cache_key = candidates
    _cache_info = info
    return info


def get_diff_functions(info: SupportInfo | None = None) -> DiffFunctions:
    """Resolve the BlenDiff calls the worker job needs (main thread)."""

    info = info or get_support()
    if not info.ready:
        raise LoreError(iface_("BlenDiff is not available."), info.message)
    api = _load_api(info.module_name)
    return DiffFunctions(
        diff_engine_cls=api["diff_engine.diff_engine"].DiffEngine,
        diff_to_dict=api["export.diff_result"].diff_to_dict,
        export_to_file=api["export.html_exporter"].export_to_file,
    )


def capture_current_scene() -> dict:
    """Serialize the current Blender scene with BlenDiff's read-only extractor.

    Must run on the main thread.  Identity stamping is disabled so opening the
    diff dialog never marks the .blend as modified.
    """

    info = get_support()
    if not info.ready:
        raise LoreError(iface_("BlenDiff is not available."), info.message)
    api = _load_api(info.module_name)
    try:
        raw = api["extractor.scene_extractor"].SceneExtractor.extract(
            bpy.context,
            stamp_identity=False,
        )
        return api["serializer.scene_serializer"].SceneSerializer().serialize(raw)
    except Exception as exc:  # noqa: BLE001 - BlenDiff extraction failure
        raise LoreError(
            iface_("The current scene could not be read by BlenDiff."),
            f"{type(exc).__name__}: {exc}",
        ) from exc


def stamp_scene_identities() -> int:
    """Stamp missing BlenDiff object ids before an add-on save.

    Only called from Save & Commit while saving; a diff itself never stamps.
    Best-effort: a stamping failure must not block saving the .blend.
    """

    info = get_support()
    if not info.ready:
        return 0
    try:
        api = _load_api(info.module_name)
        stamped = api["extractor.identity"].stamp_scene(bpy.context.scene)
        return int(stamped or 0)
    except Exception:  # noqa: BLE001 - never block a save
        traceback.print_exc()
        return 0


def build_report_path(blend_file: str, revision: RevisionEntry) -> str:
    """Return the HTML report location outside the Lore working tree."""

    stem = os.path.splitext(os.path.basename(blend_file))[0] or "scene"
    safe_stem = "".join(
        ch if ch.isalnum() or ch in "-_." else "_" for ch in stem
    ) or "scene"
    directory = ""
    try:
        directory = str(
            bpy.utils.user_resource(
                "DATAFILES",
                path="lore-blender-diff",
                create=True,
            )
            or ""
        )
    except Exception:  # noqa: BLE001 - fall back to the system temp dir
        directory = ""
    if not directory:
        directory = os.path.join(tempfile.gettempdir(), "lore-blender-diff")
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError:
        directory = tempfile.gettempdir()
    short = revision.short or "revision"
    filename = f"{safe_stem}-r{revision.revision_number}-{short}-vs-current.html"
    return os.path.join(directory, filename)


def _missing_library_warnings(output: str) -> tuple[str, ...]:
    warnings: list[str] = []
    for line in (output or "").splitlines():
        lowered = line.casefold()
        if "missing" in lowered and ("librar" in lowered or "linked" in lowered):
            text = line.strip()
            if text and text not in warnings:
                warnings.append(text[:300])
    return tuple(warnings[:3])


def _capture_revision_snapshot(
    blender_binary: str,
    blend_path: str,
    package_dir: str,
    snapshot_json_path: str,
) -> tuple[dict, tuple[str, ...]]:
    """Capture the loaded revision file's scene in a background Blender."""

    script_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "blendiff_capture.py",
    )
    command = [
        blender_binary,
        "--factory-startup",
        "--disable-autoexec",
        "--background",
        blend_path,
        "--python",
        script_path,
        "--",
        package_dir,
        snapshot_json_path,
    ]
    options: dict[str, Any] = {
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
    try:
        completed = subprocess.run(command, **options)
    except OSError as exc:
        raise LoreError(
            iface_("Blender could not be started to read the selected revision."),
            str(exc),
        ) from exc

    combined = f"{completed.stdout or ''}\n{completed.stderr or ''}"
    warnings = _missing_library_warnings(combined)
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise LoreError(
            iface_("The selected revision could not be read by BlenDiff."),
            (
                detail[-2000:]
                if detail
                else iface_("Blender exited with code {code}.").format(
                    code=completed.returncode
                )
            ),
        )

    try:
        with open(snapshot_json_path, "r", encoding="utf-8") as handle:
            snapshot = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise LoreError(
            iface_("The selected revision produced no BlenDiff snapshot."),
            f"{type(exc).__name__}: {exc}",
        ) from exc
    if not isinstance(snapshot, dict):
        raise LoreError(iface_("BlenDiff returned a malformed revision snapshot."))
    return snapshot, warnings


def diff_against_revision(
    *,
    executable: str,
    blend_file: str,
    revision: RevisionEntry,
    cache_path: str,
    report_path: str,
    blender_binary: str,
    package_dir: str,
    current_snapshot: dict,
    functions: DiffFunctions,
) -> RevisionDiffOutcome:
    """Worker-thread job: extract, capture, diff and write the HTML report.

    Touches no ``bpy`` APIs; everything Blender-specific was resolved on the
    main thread and the revision scene is read in a separate process.
    """

    snapshot_json_path = os.path.join(
        tempfile.gettempdir(),
        f"lore-blender-revision-{uuid.uuid4().hex}.json",
    )
    cache_existed_before = os.path.exists(cache_path)
    try:
        workflows.write_revision_file(
            executable,
            blend_file,
            revision.revision,
            cache_path,
        )
        revision_snapshot, warnings = _capture_revision_snapshot(
            blender_binary,
            cache_path,
            package_dir,
            snapshot_json_path,
        )
    finally:
        # Only ever remove the cache file this job created; if the path was
        # already occupied, write_revision_file refused it and it is not ours
        # to delete.
        if not cache_existed_before:
            try:
                os.unlink(cache_path)
            except OSError:
                pass
        try:
            os.unlink(snapshot_json_path)
        except OSError:
            pass

    try:
        diff = functions.diff_engine_cls().compare(revision_snapshot, current_snapshot)
        result = functions.diff_to_dict(diff)
    except Exception as exc:  # noqa: BLE001 - BlenDiff diff failure
        raise LoreError(
            iface_("BlenDiff could not compare the revision with the current scene."),
            f"{type(exc).__name__}: {exc}",
        ) from exc

    snapshot_label = iface_(
        "Lore revision #{revision} ({short}) vs. current scene"
    ).format(
        revision=revision.revision_number,
        short=revision.short,
    )
    try:
        functions.export_to_file(
            result=result,
            snapshot_label=snapshot_label,
            blend_filepath=blend_file,
            output_path=report_path,
        )
    except Exception as exc:  # noqa: BLE001 - report write failure
        raise LoreError(
            iface_("The BlenDiff report could not be written."),
            f"{type(exc).__name__}: {exc}",
        ) from exc

    return RevisionDiffOutcome(
        revision_number=revision.revision_number,
        revision_short=revision.short,
        summary=str(result.get("summary") or ""),
        has_changes=bool(result.get("has_changes")),
        report_path=report_path,
        warnings=warnings,
    )
