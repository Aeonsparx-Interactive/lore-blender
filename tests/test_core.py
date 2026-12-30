"""Core tests against the installed Lore CLI.

Each integration test creates a throw-away, offline Lore repository under
``.tmp/`` and points Lore at a throw-away global configuration directory.  It
never uses the user's repositories, credentials, service or configuration.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import unittest
import uuid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
ADDON_ROOT = PROJECT_ROOT / "src"
sys.path.insert(0, str(ADDON_ROOT))

from core import cli, models, views, workflows  # noqa: E402
from core import blendiff as blendiff_core  # noqa: E402
from core.errors import LoreError, OperationCancelled  # noqa: E402


def _complete_event(status: int, message: str = "", code: int | None = None) -> dict:
    return {
        "tagName": "complete",
        "data": {
            "status": status,
            "error": {
                "errorCode": code if code is not None else status,
                "message": message,
                "traceLocations": [],
            },
        },
    }


class PureCoreTests(unittest.TestCase):
    def test_parse_json_lines_ignores_noise_and_keeps_events(self):
        text = "\n".join(
            [
                "not json",
                json.dumps({"tagName": "log", "data": {"level": "info", "message": "hello"}}),
                json.dumps({"tagName": "complete", "data": {"status": 0, "error": {}}}),
                json.dumps({"error": "serialization failed"}),
            ]
        )
        events, errors = cli.parse_json_lines(text)
        self.assertEqual([event["tagName"] for event in events], ["log", "complete"])
        self.assertEqual(len(errors), 2)

    def test_flags_accept_both_booleans_and_integers(self):
        event = {
            "tagName": "repositoryStatusFile",
            "data": {
                "path": "scene.blend",
                "action": "keep",
                "type": "file",
                "size": 12,
                "flagStaged": True,
                "flagDirty": 1,
                "flagMerged": 0,
                "flagConflict": False,
                "flagConflictUnresolved": 0,
            },
        }
        status = models.select_file_status([event], "scene.blend")
        self.assertIsNotNone(status)
        self.assertTrue(status.staged)
        self.assertTrue(status.dirty)
        self.assertEqual(status.label(), "Staged + newer edits")

    def test_executable_resolution_is_authoritative(self):
        missing = cli.resolve_executable(str(Path.cwd() / "no-such-lore-command-for-test.exe"))
        self.assertFalse(missing.ok)
        self.assertIsNone(missing.path)
        self.assertEqual(missing.source, "preference")
        self.assertIn("does not exist", missing.error)

    def test_service_and_busy_errors_are_actionable(self):
        result = cli.CommandResult(
            argv=("lore",),
            returncode=32,
            stdout=json.dumps(_complete_event(32, "Lore service unavailable", 32)) + "\n",
            stderr="",
            events=(_complete_event(32, "Lore service unavailable", 32),),
        )
        with self.assertRaises(LoreError) as caught:
            cli.raise_on_failure(result, "Testing")
        self.assertIn("service is unavailable", caught.exception.summary)

        busy = cli.CommandResult(
            argv=("lore",),
            returncode=55,
            stdout=json.dumps(_complete_event(55, "another command uses it", 55)) + "\n",
            stderr="",
            events=(_complete_event(55, "another command uses it", 55),),
        )
        with self.assertRaises(LoreError) as caught_busy:
            cli.raise_on_failure(busy, "Testing")
        self.assertIn("Lore is busy", caught_busy.exception.summary)

    def test_sync_progress_fraction_prefers_files_then_bytes(self):
        event = {
            "tagName": "revisionSyncProgress",
            "data": {
                "fileUpdate": 1,
                "fileUpdateTotal": 4,
                "fileDelete": 0,
                "fileDeleteTotal": 0,
                "bytesUpdate": 0,
                "bytesUpdateTotal": 0,
            },
        }
        self.assertAlmostEqual(workflows._sync_progress_fraction(event), 0.25)

        event["data"].update(
            {
                "fileUpdate": 0,
                "fileUpdateTotal": 0,
                "bytesUpdate": 30,
                "bytesUpdateTotal": 120,
            }
        )
        self.assertAlmostEqual(workflows._sync_progress_fraction(event), 0.25)

        event["data"].update({"bytesUpdate": 0, "bytesUpdateTotal": 0})
        self.assertIsNone(workflows._sync_progress_fraction(event))
        self.assertIsNone(
            workflows._sync_progress_fraction({"tagName": "log", "data": {}})
        )

    def test_streaming_run_lore_reports_events_before_exit(self):
        script = (
            "import time\n"
            "print('{\"tagName\": \"one\", \"data\": {}}', flush=True)\n"
            "time.sleep(0.4)\n"
            "print('{\"tagName\": \"two\", \"data\": {}}', flush=True)\n"
        )
        seen: list[tuple[float, str]] = []
        start = time.monotonic()

        def on_event(event: dict) -> None:
            seen.append((time.monotonic() - start, event["tagName"]))

        result = cli._run_lore_streaming(
            [sys.executable, "-c", script],
            cwd=PROJECT_ROOT,
            env=None,
            timeout=None,
            on_event=on_event,
        )
        elapsed = time.monotonic() - start
        self.assertEqual([name for _, name in seen], ["one", "two"])
        self.assertLess(seen[0][0], elapsed - 0.2)
        self.assertEqual([event["tagName"] for event in result.events], ["one", "two"])
        self.assertTrue(result.successful)

    def test_streaming_run_lore_can_be_cancelled(self):
        script = (
            "import time\n"
            "print('{\"tagName\": \"one\", \"data\": {}}', flush=True)\n"
            "time.sleep(10)\n"
        )
        cancel_event = threading.Event()
        timer = threading.Timer(0.3, cancel_event.set)
        timer.start()
        start = time.monotonic()
        try:
            result = cli._run_lore_streaming(
                [sys.executable, "-c", script],
                cwd=PROJECT_ROOT,
                env=None,
                timeout=30.0,
                on_event=lambda event: None,
                cancel_event=cancel_event,
            )
        finally:
            timer.cancel()
        elapsed = time.monotonic() - start
        self.assertTrue(result.cancelled)
        self.assertFalse(result.successful)
        self.assertLess(elapsed, 5.0)
        with self.assertRaises(OperationCancelled) as caught:
            cli.raise_on_failure(result, "Testing")
        self.assertIn("cancelled", caught.exception.summary)

    def test_cancelled_result_is_unsuccessful(self):
        result = cli.CommandResult(
            argv=("lore",),
            returncode=0,
            stdout="",
            stderr="",
            cancelled=True,
        )
        self.assertFalse(result.successful)


class ViewHelperTests(unittest.TestCase):
    def setUp(self):
        self._root = PROJECT_ROOT / ".tmp" / "view-tests" / uuid.uuid4().hex
        self.repo = self._root / "repo"
        (self.repo / ".lore").mkdir(parents=True)
        (self.repo / "scenes").mkdir()
        (self.repo / "assets").mkdir()
        self.blend = self.repo / "scenes" / "main.blend"
        self.blend.write_text("main\n", encoding="utf-8")
        (self.repo / "assets" / "existing.blend").write_text("existing\n", encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self._root, ignore_errors=True)

    def test_missing_relative_libraries_filters_absolute_and_existing(self):
        missing = views.missing_relative_libraries(
            str(self.blend),
            [
                "//../assets/missing.blend",
                "//..\\assets\\missing.blend",
                "//../assets/existing.blend",
                "C:\\library\\absolute.blend",
                "/library/absolute.blend",
                "\\\\server\\share\\library.blend",
                "//../../outside.blend",
                "relative/no-prefix.blend",
                "//",
            ],
        )
        self.assertEqual(missing, ("assets/missing.blend",))

    def test_updated_view_content_preserves_existing_rules(self):
        existing = "/*\n!/scenes/\n!/assets/existing.blend"
        update = views.updated_view_content(
            existing,
            ["assets/existing.blend", "assets/missing.blend", "assets/missing.blend"],
        )
        self.assertEqual(update.added_rules, ("!/assets/missing.blend",))
        self.assertEqual(
            update.content,
            "/*\n!/scenes/\n!/assets/existing.blend\n!/assets/missing.blend\n",
        )

        again = views.updated_view_content(update.content, ["assets/missing.blend"])
        self.assertEqual(again.added_rules, ())
        self.assertEqual(again.content, update.content)

    def test_view_has_exclusions_distinguishes_exclusions_from_inclusions(self):
        self.assertTrue(views.view_has_exclusions("/*\n!/scenes/\n"))
        self.assertTrue(views.view_has_exclusions("/assets/\n!*.blend\n"))
        self.assertFalse(views.view_has_exclusions("!/libs/asset.blend\n"))
        self.assertFalse(views.view_has_exclusions("# comment only\n\n"))

    def test_paths_missing_on_disk(self):
        missing = views.paths_missing_on_disk(
            self.repo,
            ["scenes/main.blend", "assets/missing.blend", "assets\\existing.blend"],
        )
        self.assertEqual(missing, ("assets/missing.blend",))

    def test_missing_relative_files_filters_absolute_and_existing(self):
        missing = views.missing_relative_files(
            str(self.blend),
            [
                "//../assets/missing.png",
                "//..\\assets\\missing.png",
                "//../assets/existing.blend",
                "C:\\textures\\absolute.png",
                "/textures/absolute.png",
                "//../../outside.png",
            ],
        )
        self.assertEqual(missing, ("assets/missing.png",))

    def test_updated_view_content_adds_directory_rules(self):
        update = views.updated_view_content(
            "/*\n!/scenes/\n",
            ["scenes/texture.png"],
            directory_paths=["assets", "assets", "assets/"],
        )
        self.assertEqual(update.added_rules, ("!/scenes/texture.png", "!/assets/"))
        self.assertEqual(
            update.content,
            "/*\n!/scenes/\n!/scenes/texture.png\n!/assets/\n",
        )
        again = views.updated_view_content(
            update.content,
            [],
            directory_paths=["assets"],
        )
        self.assertEqual(again.added_rules, ())
        self.assertEqual(again.content, update.content)


class BlenDiffHelperTests(unittest.TestCase):
    def setUp(self):
        self._root = PROJECT_ROOT / ".tmp" / "blendiff-tests" / uuid.uuid4().hex
        self.repo = self._root / "repo"
        self.repo.mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self._root, ignore_errors=True)

    def test_version_constraint_accepts_only_supported_range(self):
        self.assertTrue(blendiff_core.version_satisfies("0.9.0"))
        self.assertTrue(blendiff_core.version_satisfies("0.9.7"))
        self.assertTrue(blendiff_core.version_satisfies((0, 9, 0)))
        self.assertTrue(blendiff_core.version_satisfies("v0.9.2"))
        self.assertFalse(blendiff_core.version_satisfies("0.8.9"))
        self.assertFalse(blendiff_core.version_satisfies("0.10.0"))
        self.assertFalse(blendiff_core.version_satisfies("1.0.0"))
        self.assertFalse(blendiff_core.version_satisfies("not a version"))
        self.assertFalse(blendiff_core.version_satisfies(None))

    def test_revision_cache_path_is_unique_beside_the_blend(self):
        blend = self.repo / "shot.blend"
        first = blendiff_core.revision_cache_path(str(blend), "ABCDEF123456", token="one")
        second = blendiff_core.revision_cache_path(str(blend), "ABCDEF123456", token="two")
        self.assertEqual(Path(first).parent, blend.parent)
        self.assertTrue(first.endswith(".blendiffcache"))
        self.assertIn("ABCDEF12", Path(first).name)
        self.assertNotEqual(first, second)

    def test_parse_file_history_pairs_metadata_events(self):
        def history():
            return {
                "tagName": "fileHistory",
                "data": {
                    "path": "scene.blend",
                    "revision": "a" * 64,
                    "revisionNumber": 2,
                    "action": "keep",
                    "size": 10,
                },
            }

        def metadata(key, value):
            return {"tagName": "metadata", "data": {"key": key, "value": value}}

        events = [
            history(),
            metadata("branch", {"tagName": "context", "data": "b"}),
            metadata("timestamp", {"tagName": "numeric", "data": 1750000000000}),
            metadata("message", {"tagName": "string", "data": "Second change"}),
            {
                "tagName": "fileHistory",
                "data": {
                    "path": "scene.blend",
                    "revision": "b" * 64,
                    "revisionNumber": 1,
                    "action": "add",
                    "size": 8,
                },
            },
            metadata("timestamp", {"tagName": "numeric", "data": 1700000000000}),
            metadata("message", {"tagName": "string", "data": "Initial"}),
        ]
        entries = models.parse_file_history(events)
        self.assertEqual([entry.revision_number for entry in entries], [2, 1])
        self.assertEqual(entries[0].message, "Second change")
        self.assertEqual(entries[0].timestamp_ms, 1750000000000)
        self.assertEqual(entries[0].short, "aaaaaaaa")
        self.assertEqual(entries[1].message, "Initial")
        self.assertEqual(entries[1].action, "add")
        self.assertIn("Second change", entries[0].label())

    def test_parse_file_history_skips_zero_revision(self):
        events = [
            {
                "tagName": "fileHistory",
                "data": {
                    "revision": "0" * 64,
                    "revisionNumber": 0,
                    "action": "keep",
                },
            }
        ]
        self.assertEqual(models.parse_file_history(events), [])


class LoreWorkflowIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.lore = shutil.which("lore")
        if not self.lore:
            self.skipTest("Lore CLI is not installed")

        self._old_env = {
            key: os.environ.get(key)
            for key in ("LORE_GLOBAL_PATH", "LORE_USE_SERVICE")
        }
        self._test_root = PROJECT_ROOT / ".tmp" / "core-tests" / uuid.uuid4().hex
        self._global = self._test_root / "lore-global"
        self.repo = self._test_root / "repo"
        self._global.mkdir(parents=True)
        self.repo.mkdir(parents=True)
        os.environ["LORE_GLOBAL_PATH"] = str(self._global)
        os.environ["LORE_USE_SERVICE"] = "0"

        result = subprocess.run(
            [self.lore, "--offline", "repository", "create"],
            cwd=self.repo,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        if result.returncode != 0:
            self.fail(f"Could not create test repository: {result.stdout}\n{result.stderr}")

        self.scene = self.repo / "scene.blend"
        self.other = self.repo / "other.txt"
        self.new_file = self.repo / "new.blend"
        self.scene.write_text("main scene\n", encoding="utf-8")
        self.other.write_text("other\n", encoding="utf-8")
        self._stage(self.scene, self.other)
        self._commit_cli("Initial import")

    def tearDown(self):
        shutil.rmtree(self._test_root, ignore_errors=True)
        for key, value in self._old_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def _lore(self, *args: str):
        result = cli.run_lore(self.lore, list(args), cwd=self.repo)
        cli.raise_on_failure(result, "Test setup")
        return result

    def _stage(self, *paths: Path):
        for path in paths:
            self._lore("stage", "--", str(path))

    def _commit_cli(self, message: str):
        self._lore("commit", "--", message)

    def _current_branch(self) -> str:
        result = self._lore("branch", "list")
        current = [branch.name for branch in models.parse_branches(result.events) if branch.is_current]
        self.assertEqual(len(current), 1)
        return current[0]

    def _ensure_branch(self, name: str):
        if self._current_branch() != name:
            self._lore("branch", "switch", "--", name)

    def test_status_commit_only_current_file_and_leave_other_dirty(self):
        self.scene.write_text("main scene\nlocal edit\n", encoding="utf-8")
        self.other.write_text("other\nlocal edit\n", encoding="utf-8")

        bundle = workflows.refresh_status(self.lore, str(self.scene))
        self.assertEqual(bundle.snapshot.repo.branch_name, "main")
        self.assertEqual(bundle.snapshot.repo.revision_number, 1)
        self.assertIsNotNone(bundle.snapshot.file)
        self.assertEqual(bundle.snapshot.file.label(), "Modified")
        self.assertTrue(bundle.branches)
        self.assertIsNone(bundle.branch_error)

        outcome = workflows.commit_file(self.lore, str(self.scene), "Update scene")
        self.assertEqual(outcome.revision_number, 2)
        self.assertEqual(outcome.branch_name, "main")

        clean = workflows.refresh_status(self.lore, str(self.scene))
        self.assertIsNone(clean.snapshot.file)
        self._lore("status", "--scan", "--", str(self.other))
        other_state = models.all_status_files(
            self._lore("status").events
        )
        dirty_other = [item for item in other_state if item.path == "other.txt"]
        self.assertEqual(len(dirty_other), 1)
        self.assertTrue(dirty_other[0].dirty)
        self.assertFalse(dirty_other[0].staged)

    def test_commit_refuses_when_another_file_is_staged(self):
        self.other.write_text("other\nstaged edit\n", encoding="utf-8")
        self._stage(self.other)
        self.scene.write_text("main scene\nmy edit\n", encoding="utf-8")

        with self.assertRaises(LoreError) as caught:
            workflows.commit_file(self.lore, str(self.scene), "Must not commit")
        self.assertIn("Other files are already staged", caught.exception.summary)
        self.assertIn("other.txt", caught.exception.detail)

        self._lore("status", "--scan", "--", str(self.scene))
        status = self._lore("status")
        files = models.all_status_files(status.events)
        other = next(item for item in files if item.path == "other.txt")
        scene = next(item for item in files if item.path == "scene.blend")
        self.assertTrue(other.staged)
        self.assertFalse(scene.staged)
        self.assertTrue(scene.dirty)

    def test_commit_rejects_missing_changes(self):
        with self.assertRaises(LoreError) as caught:
            workflows.commit_file(self.lore, str(self.scene), "Nothing to do")
        self.assertIn("No changes", caught.exception.summary)
        self.assertEqual(
            workflows.refresh_status(self.lore, str(self.scene)).snapshot.repo.revision_number,
            1,
        )

    def test_commit_adds_new_file(self):
        self.new_file.write_text("new scene\n", encoding="utf-8")
        before = workflows.refresh_status(self.lore, str(self.new_file))
        self.assertIsNotNone(before.snapshot.file)
        self.assertTrue(before.snapshot.file.is_new)
        self.assertEqual(before.snapshot.file.label(), "New (not in depot)")

        outcome = workflows.commit_file(self.lore, str(self.new_file), "Add scene")
        self.assertEqual(outcome.revision_number, 2)
        after = workflows.refresh_status(self.lore, str(self.new_file))
        self.assertIsNone(after.snapshot.file)

    def test_discard_dirty_and_staged_file(self):
        self.scene.write_text("main scene\nstaged edit\n", encoding="utf-8")
        self._stage(self.scene)
        staged = workflows.refresh_status(self.lore, str(self.scene))
        self.assertTrue(staged.snapshot.file.staged)
        self.assertEqual(staged.snapshot.file.label(), "Staged + newer edits")

        outcome = workflows.discard_file(self.lore, str(self.scene))
        self.assertTrue(outcome.reset_ran)
        self.assertTrue(outcome.was_staged)
        self.assertEqual(self.scene.read_text(encoding="utf-8"), "main scene\n")
        after = workflows.refresh_status(self.lore, str(self.scene))
        self.assertIsNone(after.snapshot.file)

        self.scene.write_text("main scene\nunstaged edit\n", encoding="utf-8")
        outcome = workflows.discard_file(self.lore, str(self.scene))
        self.assertTrue(outcome.reset_ran)
        self.assertFalse(outcome.was_staged)
        self.assertEqual(self.scene.read_text(encoding="utf-8"), "main scene\n")

    def test_discard_refuses_new_file_without_deleting_it(self):
        self.new_file.write_text("new scene\n", encoding="utf-8")
        with self.assertRaises(LoreError) as caught:
            workflows.discard_file(self.lore, str(self.new_file))
        self.assertIn("no committed version", caught.exception.summary)
        self.assertTrue(self.new_file.exists())
        self.assertEqual(self.new_file.read_text(encoding="utf-8"), "new scene\n")

    def test_switch_branch_and_local_branch_listing(self):
        self._lore("branch", "create", "--", "feature")
        self._ensure_branch("feature")
        self.scene.write_text("feature scene\n", encoding="utf-8")
        self._stage(self.scene)
        self._commit_cli("Feature version")
        self._ensure_branch("main")

        bundle = workflows.refresh_status(self.lore, str(self.scene))
        self.assertEqual(bundle.snapshot.repo.branch_name, "main")
        self.assertEqual(
            {branch.name for branch in bundle.branches},
            {"feature", "main"},
        )

        outcome = workflows.switch_branch(self.lore, str(self.scene), "feature")
        self.assertEqual(outcome.branch_name, "feature")
        self.assertEqual(self._current_branch(), "feature")
        self.assertEqual(self.scene.read_text(encoding="utf-8"), "feature scene\n")

        outcome = workflows.switch_branch(self.lore, str(self.scene), "main")
        self.assertEqual(outcome.branch_name, "main")
        self.assertEqual(self._current_branch(), "main")
        self.assertEqual(self.scene.read_text(encoding="utf-8"), "main scene\n")

    def test_switch_branch_is_blocked_by_current_file_changes(self):
        self._lore("branch", "create", "--", "feature")
        self._ensure_branch("main")
        self.scene.write_text("main scene\ndirty\n", encoding="utf-8")

        with self.assertRaises(LoreError) as caught:
            workflows.switch_branch(self.lore, str(self.scene), "feature")
        self.assertIn("local Lore changes", caught.exception.summary)
        self.assertEqual(self._current_branch(), "main")

    def test_commit_requires_a_message(self):
        self.scene.write_text("main scene\nedit\n", encoding="utf-8")
        with self.assertRaises(LoreError) as caught:
            workflows.commit_file(self.lore, str(self.scene), "   ")
        self.assertIn("commit message", caught.exception.summary)

    def test_file_revisions_and_revision_extraction(self):
        self.scene.write_text("main scene\nsecond\n", encoding="utf-8")
        workflows.commit_file(self.lore, str(self.scene), "Second scene")

        revisions = workflows.list_file_revisions(self.lore, str(self.scene))
        self.assertEqual([entry.revision_number for entry in revisions], [2, 1])
        self.assertEqual(revisions[0].message, "Second scene")
        self.assertEqual(revisions[1].message, "Initial import")
        self.assertTrue(revisions[0].revision)
        self.assertNotEqual(revisions[0].revision, revisions[1].revision)

        limited = workflows.list_file_revisions(self.lore, str(self.scene), limit=1)
        self.assertEqual([entry.revision_number for entry in limited], [2])

        bundle = workflows.refresh_status(
            self.lore,
            str(self.scene),
            include_revisions=True,
        )
        self.assertEqual([entry.revision_number for entry in bundle.revisions], [2, 1])
        self.assertIsNone(bundle.revision_error)

        output = self._test_root / "revision.blendiffcache"
        workflows.write_revision_file(
            self.lore,
            str(self.scene),
            revisions[1].revision,
            str(output),
        )
        self.assertEqual(output.read_text(encoding="utf-8"), "main scene\n")

        with self.assertRaises(LoreError) as caught:
            workflows.write_revision_file(
                self.lore,
                str(self.scene),
                revisions[1].revision,
                str(output),
            )
        self.assertIn("already exists", caught.exception.summary)

    def test_file_history_for_untracked_file_is_empty(self):
        self.new_file.write_text("new\n", encoding="utf-8")
        self.assertEqual(
            workflows.list_file_revisions(self.lore, str(self.new_file)),
            (),
        )
        bundle = workflows.refresh_status(
            self.lore,
            str(self.new_file),
            include_revisions=True,
        )
        self.assertEqual(bundle.revisions, ())
        self.assertIsNone(bundle.revision_error)

    def test_sync_view_requires_existing_view_filter(self):
        with self.assertRaises(LoreError) as caught:
            workflows.sync_view_for_libraries(self.lore, str(self.scene), ("other.txt",))
        self.assertIn("no view filter", caught.exception.summary)

    def test_sync_view_materializes_missing_libraries(self):
        libs = self.repo / "libs"
        libs.mkdir()
        lib_asset = libs / "asset.blend"
        lib_other = libs / "other.blend"
        lib_asset.write_text("asset library\n", encoding="utf-8")
        lib_other.write_text("other library\n", encoding="utf-8")
        self._stage(lib_asset, lib_other)
        self._commit_cli("Add libraries")

        view_file = self._test_root / "initial.view"
        view_file.write_text("/*\n!/scene.blend\n", encoding="utf-8")
        self._lore("sync", "--view", str(view_file))
        self.assertTrue(self.scene.is_file())
        self.assertFalse(self.other.exists())
        self.assertFalse(lib_asset.exists())
        self.assertFalse(lib_other.exists())

        progress_values: list[float] = []
        outcome = workflows.sync_view_for_libraries(
            self.lore,
            str(self.scene),
            ("libs\\asset.blend",),
            on_progress=progress_values.append,
        )
        self.assertEqual(outcome.added_rules, ("!/libs/asset.blend",))
        self.assertEqual(outcome.revision_number, 2)
        self.assertTrue(progress_values)
        self.assertEqual(progress_values, sorted(progress_values))
        self.assertAlmostEqual(progress_values[-1], 1.0)
        self.assertTrue(all(0.0 <= value <= 1.0 for value in progress_values))
        self.assertTrue(lib_asset.is_file())
        self.assertEqual(lib_asset.read_text(encoding="utf-8"), "asset library\n")
        self.assertFalse(lib_other.exists())

        view_text = (self.repo / ".lore" / "view").read_text(encoding="utf-8")
        self.assertIn("!/scene.blend", view_text)
        self.assertIn("!/libs/asset.blend", view_text)
        self.assertNotIn("!/libs/other.blend", view_text)
        leftovers = [
            path
            for path in (self.repo / ".lore").iterdir()
            if path.name.startswith("lore-blender-view-")
        ]
        self.assertEqual(leftovers, [])

        bundle = workflows.refresh_status(self.lore, str(self.scene))
        self.assertEqual(bundle.snapshot.repo.branch_name, "main")
        self.assertIsNone(bundle.snapshot.file)

        with self.assertRaises(LoreError) as caught:
            workflows.sync_view_for_libraries(self.lore, str(self.scene), ())
        self.assertIn("No missing linked libraries", caught.exception.summary)

    def test_sync_view_includes_linked_library_folder(self):
        libs = self.repo / "libs"
        nested_dir = libs / "nested"
        textures = libs / "textures"
        nested_dir.mkdir(parents=True)
        textures.mkdir(parents=True)
        lib_a = libs / "a.blend"
        lib_b = nested_dir / "b.blend"
        tex_a = libs / "a.png"
        tex_b = textures / "b.png"
        for path, content in (
            (lib_a, "library a\n"),
            (lib_b, "library b\n"),
            (tex_a, "texture a\n"),
            (tex_b, "texture b\n"),
        ):
            path.write_text(content, encoding="utf-8")
        self._stage(lib_a, lib_b, tex_a, tex_b)
        self._commit_cli("Add library folder")

        view_file = self._test_root / "initial.view"
        view_file.write_text("/*\n!/scene.blend\n", encoding="utf-8")
        self._lore("sync", "--view", str(view_file))
        self.assertTrue(self.scene.is_file())
        self.assertFalse(lib_a.exists())
        self.assertFalse(lib_b.exists())
        self.assertFalse(tex_a.exists())
        self.assertFalse(tex_b.exists())

        progress_values: list[float] = []
        outcome = workflows.sync_view_for_libraries(
            self.lore,
            str(self.scene),
            ("libs/a.blend",),
            on_progress=progress_values.append,
            linked_libraries=("//libs/a.blend",),
        )
        self.assertEqual(outcome.added_rules, ("!/libs/",))
        self.assertEqual(outcome.synced_paths, ("libs/a.blend",))
        self.assertEqual(outcome.synced_directories, ("libs",))
        self.assertEqual(outcome.revision_number, 2)
        self.assertTrue(lib_a.is_file())
        self.assertTrue(lib_b.is_file())
        self.assertTrue(tex_a.is_file())
        self.assertTrue(tex_b.is_file())
        self.assertTrue(progress_values)
        self.assertEqual(progress_values, sorted(progress_values))
        self.assertAlmostEqual(progress_values[-1], 1.0)
        view_text = (self.repo / ".lore" / "view").read_text(encoding="utf-8")
        self.assertIn("!/libs/", view_text)
        leftovers = [
            path
            for path in (self.repo / ".lore").iterdir()
            if path.name.startswith("lore-blender-view-")
        ]
        self.assertEqual(leftovers, [])

    def test_sync_view_adds_folder_for_present_library(self):
        libs = self.repo / "libs"
        libs.mkdir()
        lib_a = libs / "a.blend"
        tex_a = libs / "a.png"
        lib_a.write_text("library a\n", encoding="utf-8")
        tex_a.write_text("texture a\n", encoding="utf-8")
        self._stage(lib_a, tex_a)
        self._commit_cli("Add library and texture")

        view_file = self._test_root / "present.view"
        view_file.write_text("/*\n!/scene.blend\n!/libs/a.blend\n", encoding="utf-8")
        self._lore("sync", "--view", str(view_file))
        self.assertTrue(lib_a.is_file())
        self.assertFalse(tex_a.exists())

        progress_values: list[float] = []
        outcome = workflows.sync_view_for_libraries(
            self.lore,
            str(self.scene),
            (),
            on_progress=progress_values.append,
            linked_libraries=("//libs/a.blend",),
        )
        self.assertEqual(outcome.added_rules, ("!/libs/",))
        self.assertEqual(outcome.synced_paths, ())
        self.assertEqual(outcome.synced_directories, ("libs",))
        self.assertTrue(tex_a.is_file())
        self.assertTrue(progress_values)
        self.assertEqual(progress_values, sorted(progress_values))
        self.assertAlmostEqual(progress_values[-1], 1.0)

    def test_sync_view_root_library_falls_back_to_file_rule(self):
        lib_top = self.repo / "top.blend"
        lib_top.write_text("top library\n", encoding="utf-8")
        self._stage(lib_top)
        self._commit_cli("Add root library")

        view_file = self._test_root / "root.view"
        view_file.write_text("/*\n!/scene.blend\n", encoding="utf-8")
        self._lore("sync", "--view", str(view_file))
        self.assertFalse(lib_top.exists())

        outcome = workflows.sync_view_for_libraries(
            self.lore,
            str(self.scene),
            ("top.blend",),
            linked_libraries=("//top.blend",),
        )
        self.assertEqual(outcome.added_rules, ("!/top.blend",))
        self.assertEqual(outcome.synced_paths, ("top.blend",))
        self.assertEqual(outcome.synced_directories, ())
        self.assertTrue(lib_top.is_file())


if __name__ == "__main__":
    unittest.main()
