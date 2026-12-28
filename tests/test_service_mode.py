"""Optional service-mode check on a dedicated Lore socket.

The add-on itself does not force service routing; it inherits Blender's
environment.  This test starts a throw-away service on its own socket and runs
the core workflows through it to verify that Lore's relayed output is handled
exactly like standalone output.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ADDON_ROOT = PROJECT_ROOT / "lore_for_blender"
sys.path.insert(0, str(ADDON_ROOT))

from core import cli, models, workflows  # noqa: E402


def _run(command: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        cwd=cwd,
        env=env,
        text=True,
        encoding="utf-8",
        errors="replace",
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


class ServiceModeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lore = shutil.which("lore")
        if not cls.lore:
            raise unittest.SkipTest("Lore CLI is not installed")

        cls._old_env = {
            key: os.environ.get(key)
            for key in (
                "LORE_GLOBAL_PATH",
                "LORE_SERVICE_SOCKET",
                "LORE_USE_SERVICE",
                "LORE_SERVICE_EXECUTABLE",
            )
        }
        cls._root = PROJECT_ROOT / ".tmp" / "service-tests" / uuid.uuid4().hex
        cls._global = cls._root / "lore-global"
        cls._socket = "lore_blender_test_" + uuid.uuid4().hex[:12]
        cls.repo = cls._root / "repo"
        cls._root.mkdir(parents=True)
        cls.repo.mkdir(parents=True)

        cls._service_env = os.environ.copy()
        cls._service_env.update(
            {
                "LORE_GLOBAL_PATH": str(cls._global),
                "LORE_SERVICE_SOCKET": cls._socket,
                "LORE_USE_SERVICE": "1",
                "LORE_SERVICE_EXECUTABLE": cls.lore,
            }
        )
        for key, value in cls._service_env.items():
            if key.startswith("LORE_"):
                os.environ[key] = value

        start = _run([cls.lore, "service", "start"], cls.repo, cls._service_env)
        if start.returncode != 0:
            cls._restore_environment()
            shutil.rmtree(cls._root, ignore_errors=True)
            raise unittest.SkipTest(
                "Could not start a dedicated Lore service:\n"
                + (start.stdout or "")
                + (start.stderr or "")
            )

        status = _run([cls.lore, "service", "status"], cls.repo, cls._service_env)
        if "Lore service is running" not in status.stdout:
            cls._stop_service()
            cls._restore_environment()
            shutil.rmtree(cls._root, ignore_errors=True)
            raise unittest.SkipTest("Dedicated Lore service did not become reachable")

        create = _run(
            [cls.lore, "--offline", "repository", "create"],
            cls.repo,
            cls._service_env,
        )
        if create.returncode != 0:
            cls._stop_service()
            cls._restore_environment()
            shutil.rmtree(cls._root, ignore_errors=True)
            raise AssertionError(
                "Could not create repository through the service:\n"
                + create.stdout
                + create.stderr
            )

        cls.scene = cls.repo / "scene.blend"
        cls.other = cls.repo / "other.txt"
        cls.scene.write_text("service main\n", encoding="utf-8")
        cls.other.write_text("service other\n", encoding="utf-8")
        core = cli.run_lore(cls.lore, ["stage", "--", str(cls.scene), str(cls.other)], cwd=cls.repo)
        cli.raise_on_failure(core, "Staging fixture")
        commit = cli.run_lore(cls.lore, ["commit", "--", "Initial service import"], cwd=cls.repo)
        cli.raise_on_failure(commit, "Committing fixture")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "lore", None):
            cls._stop_service()
        if getattr(cls, "_root", None) is not None:
            shutil.rmtree(cls._root, ignore_errors=True)
        if getattr(cls, "_old_env", None) is not None:
            cls._restore_environment()

    @classmethod
    def _stop_service(cls):
        if cls._service_env:
            _run([cls.lore, "service", "stop"], cls.repo, cls._service_env)

    @classmethod
    def _restore_environment(cls):
        for key, value in cls._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def test_status_commit_switch_and_discard_via_service(self):
        # A no-op status call through the relay already proves the service is
        # being used with our dedicated socket; model output is identical.
        status_json = _run(
            [self.lore, "--json", "service", "status"],
            self.repo,
            self._service_env,
        )
        events = [
            json.loads(line)
            for line in status_json.stdout.splitlines()
            if line.strip().startswith("{")
        ]
        running = next(
            event["data"]["running"]
            for event in events
            if event.get("tagName") == "serviceStatus"
        )
        self.assertEqual(running, 1)

        before = workflows.refresh_status(self.lore, str(self.scene))
        self.assertEqual(before.snapshot.repo.branch_name, "main")
        self.assertEqual(before.snapshot.repo.revision_number, 1)
        self.assertIsNone(before.snapshot.file)

        self.scene.write_text("service main\nedit through relay\n", encoding="utf-8")
        outcome = workflows.commit_file(self.lore, str(self.scene), "Service commit")
        self.assertEqual(outcome.revision_number, 2)

        # A second file being dirty (not staged) must still be left over.
        self.other.write_text("service other\nlocal dirty\n", encoding="utf-8")
        bundle = workflows.refresh_status(self.lore, str(self.scene))
        self.assertIsNone(bundle.snapshot.file)
        workflows.discard_file(self.lore, str(self.other))

        create = cli.run_lore(
            self.lore,
            ["branch", "create", "--", "feature"],
            cwd=self.repo,
        )
        cli.raise_on_failure(create, "Creating feature branch")
        result = cli.run_lore(self.lore, ["branch", "list"], cwd=self.repo, local=True)
        current = next(
            branch.name for branch in models.parse_branches(result.events) if branch.is_current
        )
        if current != "feature":
            switch = cli.run_lore(self.lore, ["branch", "switch", "--", "feature"], cwd=self.repo)
            cli.raise_on_failure(switch, "Switching to feature")
        self.scene.write_text("service feature\n", encoding="utf-8")
        stage = cli.run_lore(self.lore, ["stage", "--", str(self.scene)], cwd=self.repo)
        cli.raise_on_failure(stage, "Staging feature scene")
        commit = cli.run_lore(self.lore, ["commit", "--", "Feature service scene"], cwd=self.repo)
        cli.raise_on_failure(commit, "Committing feature scene")
        switch = cli.run_lore(self.lore, ["branch", "switch", "--", "main"], cwd=self.repo)
        cli.raise_on_failure(switch, "Switching back to main")

        switched = workflows.switch_branch(self.lore, str(self.scene), "feature")
        self.assertEqual(switched.branch_name, "feature")
        self.assertEqual(self.scene.read_text(encoding="utf-8"), "service feature\n")

        self.scene.write_text("service feature\ndirty\n", encoding="utf-8")
        discarded = workflows.discard_file(self.lore, str(self.scene))
        self.assertTrue(discarded.reset_ran)
        self.assertEqual(self.scene.read_text(encoding="utf-8"), "service feature\n")


if __name__ == "__main__":
    unittest.main()
