"""Serialize one .blend scene with BlenDiff inside a background Blender.

Usage (normally invoked by the add-on):

    blender --factory-startup --background <file.blend> \\
        --python blendiff_capture.py -- <blendiff-package-dir> <output.json>

BlenDiff's extractor needs ``bpy`` to read the scene, while its diff engine is
pure Python.  Running extraction in a separate background Blender keeps the
historical revision out of the user's session, so unsaved work is never
touched.  This script imports the BlenDiff package directly from its directory
instead of relying on it being enabled in that process.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import traceback


def _arguments() -> tuple[str, str]:
    if "--" not in sys.argv:
        raise SystemExit("expected -- <blendiff-package-dir> <output.json>")
    values = sys.argv[sys.argv.index("--") + 1 :]
    if len(values) != 2:
        raise SystemExit("expected -- <blendiff-package-dir> <output.json>")
    return values[0], values[1]


def _load_blendiff(package_dir: str) -> object:
    init_file = os.path.join(package_dir, "__init__.py")
    spec = importlib.util.spec_from_file_location(
        "blendiff",
        init_file,
        submodule_search_locations=[package_dir],
    )
    if spec is None or spec.loader is None:
        raise RuntimeError(f"BlenDiff could not be loaded from {package_dir}")
    module = importlib.util.module_from_spec(spec)
    sys.modules["blendiff"] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    package_dir, output_path = _arguments()
    try:
        import bpy

        _load_blendiff(package_dir)
        from blendiff.extractor.scene_extractor import SceneExtractor
        from blendiff.serializer.scene_serializer import SceneSerializer

        if bpy.context.scene is None:
            raise RuntimeError("No scene was loaded from the revision file.")
        raw = SceneExtractor.extract(bpy.context, stamp_identity=False)
        scene = SceneSerializer().serialize(raw)
        directory = os.path.dirname(os.path.abspath(output_path))
        if directory:
            os.makedirs(directory, exist_ok=True)
        with open(output_path, "w", encoding="utf-8") as handle:
            json.dump(scene, handle)
        return 0
    except BaseException:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
