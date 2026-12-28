"""Build a real .blend fixture repository for manual/GUI smoke tests.

Usage:
    python tests/build_ui_fixture.py <destination-directory>

The destination receives ``repo/`` and ``lore-global/`` plus the helper
Blender scripts used to build the fixture.  Nothing outside the destination
is touched: the Lore CLI is pointed at a private global configuration via
``LORE_GLOBAL_PATH`` and forced to run standalone.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path


def run(command: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    print("+", " ".join(str(part) for part in command))
    completed = subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if completed.stdout.strip():
        print(completed.stdout.strip())
    if completed.stderr.strip():
        print(completed.stderr.strip())
    if completed.returncode != 0:
        raise SystemExit(f"Command failed with {completed.returncode}: {command}")
    return completed


def lore_json(lore: str, args: list[str], cwd: Path, env: dict[str, str]) -> list[dict]:
    completed = run([lore, "--json", *args], cwd=cwd, env=env)
    events = []
    for line in completed.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        value = json.loads(line)
        if isinstance(value, dict) and value.get("tagName"):
            events.append(value)
    return events


def current_branch(lore: str, cwd: Path, env: dict[str, str]) -> str:
    events = lore_json(lore, ["--local", "branch", "list"], cwd, env)
    for event in events:
        data = event.get("data", {})
        if event.get("tagName") == "branchListEntry" and data.get("isCurrent"):
            return str(data["name"])
    raise SystemExit("No current branch found")


def commit_all(lore: str, cwd: Path, env: dict[str, str], message: str, paths: list[str]) -> None:
    run([lore, "stage", "--", *paths], cwd=cwd, env=env)
    run([lore, "commit", "--", message], cwd=cwd, env=env)


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__)
        return 2
    destination = Path(sys.argv[1]).resolve()
    if destination.exists():
        shutil.rmtree(destination)
    repo = destination / "repo"
    global_config = destination / "lore-global"
    repo.mkdir(parents=True)
    global_config.mkdir(parents=True)

    lore = shutil.which("lore")
    if not lore:
        raise SystemExit("lore is not on PATH")
    blender_value = (
        sys.argv[2]
        if len(sys.argv) > 2
        else os.environ.get(
            "BLENDER_BINARY",
            r"C:\Users\Luqman\Documents\Blender Launcher\bl_symlink\blender.exe",
        )
    )
    blender = Path(blender_value)
    if not blender.is_file():
        raise SystemExit(f"Blender was not found at {blender}")

    env = os.environ.copy()
    env["LORE_GLOBAL_PATH"] = str(global_config)
    env["LORE_USE_SERVICE"] = "0"

    run([lore, "--offline", "repository", "create"], cwd=repo, env=env)

    blend = repo / "shots" / "hero.blend"
    blend.parent.mkdir(parents=True)
    make_main = destination / "make_main.py"
    make_main.write_text(
        "import bpy\n"
        "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
        "bpy.context.preferences.filepaths.save_version = 0\n"
        "bpy.ops.mesh.primitive_cube_add()\n"
        "bpy.context.object.name = 'MainCube'\n"
        f"bpy.ops.wm.save_as_mainfile(filepath={str(blend)!r})\n",
        encoding="utf-8",
    )
    run(
        [str(blender), "--factory-startup", "--background", "--python", str(make_main)],
        cwd=destination,
    )
    commit_all(lore, repo, env, "Initial hero scene", ["shots/hero.blend"])
    print("Branch before create:", current_branch(lore, repo, env))

    run([lore, "branch", "create", "--", "feature"], cwd=repo, env=env)
    print("Branch after create:", current_branch(lore, repo, env))

    make_feature = destination / "make_feature.py"
    make_feature.write_text(
        "import bpy\n"
        f"bpy.ops.wm.open_mainfile(filepath={str(blend)!r})\n"
        "bpy.context.preferences.filepaths.save_version = 0\n"
        "for obj in list(bpy.data.objects):\n"
        "    obj.name = 'FeatureCube'\n"
        "bpy.ops.wm.save_mainfile()\n",
        encoding="utf-8",
    )
    run(
        [str(blender), "--factory-startup", "--background", "--python", str(make_feature)],
        cwd=destination,
    )
    commit_all(lore, repo, env, "Feature hero scene", ["shots/hero.blend"])
    print("Branch after feature commit:", current_branch(lore, repo, env))

    run([lore, "branch", "switch", "--", "main"], cwd=repo, env=env)
    print("Branch after switch:", current_branch(lore, repo, env))

    for backup in repo.rglob("*.blend1"):
        backup.unlink()

    inspect = destination / "inspect.py"
    inspect.write_text(
        "import bpy\n"
        "print('OBJECTS', sorted(obj.name for obj in bpy.data.objects))\n",
        encoding="utf-8",
    )
    result = run(
        [
            str(blender),
            "--factory-startup",
            "--background",
            str(blend),
            "--python",
            str(inspect),
        ],
        cwd=destination,
    )
    print("Main fixture objects:", result.stdout.strip())
    print("Fixture ready at", destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
