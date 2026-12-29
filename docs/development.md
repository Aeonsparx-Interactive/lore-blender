# Development

### Build and validate

Use Blender's extension command:

```powershell
blender --factory-startup --command extension validate src
blender --factory-startup --command extension build --source-dir src --output-dir dist
```

The built package is `dist/lore_for_blender-0.1.0.zip`.

### Automated tests

Requires Python 3.10+ and the installed Lore CLI:

```powershell
python -m unittest discover -s tests -p "test_*.py" -v
```

The tests create disposable offline Lore repositories and throw-away Lore
global configurations under `.tmp/`, run local commits only, and clean up
after themselves. A dedicated service test starts and stops its own Lore
service on a unique socket; it does not use or alter a user's running service.

### Manual Blender GUI checks

The repository also contains scripts used to verify registration, panels,
dialogs, preferences, and the complete modal workflow in a real Blender GUI.
They are not part of the extension package. They assume the extension is
installed in `user_default` and enabled:

```powershell
blender --command extension install-file -r user_default -e dist\lore_for_blender-0.1.0.zip
```

Typical flow:

1. Build a two-branch `.blend` fixture:

   ```powershell
   python tests\build_ui_fixture.py .tmp\ui-fixture
   ```

   Pass the Blender executable as a second argument if it is not at the
   default Blender Launcher path.

2. Launch Blender with an isolated profile and the test fixture, pointing
   `LORE_GLOBAL_PATH` at the fixture's throw-away Lore configuration and
   optionally `LORE_BLENDER_TEST_OUT` at an output directory. For example, the
   workflow script:

   ```powershell
   $env:BLENDER_USER_RESOURCES = "$PWD\.tmp\blender-profile"
   $env:LORE_GLOBAL_PATH = "$PWD\.tmp\ui-fixture\lore-global"
   $env:LORE_USE_SERVICE = "0"
   $env:LORE_BLENDER_TEST_OUT = "$PWD\.tmp\ui-shots"
   blender --window-geometry 100 100 1200 800 `
     .tmp\ui-fixture\repo\shots\hero.blend `
     --python tests\ui_workflow_smoke.py
   ```

   The other scripts are `tests\ui_smoke_panel.py`,
   `tests\ui_prefs_smoke.py`, `tests\ui_dialogs_smoke.py`, and
   `tests\ui_missing_file_smoke.py`. The dialogs script reads
   `LORE_BLENDER_DIALOG` as `branch`, `commit`, or `discard`.

   Revision diffing additionally needs BlenDiff `>=0.9.0,<0.10.0` installed and
   enabled in the isolated profile alongside the extension. Without it, **Diff
   Revision** is disabled and the panel shows why; core tests still cover
   revision history parsing and revision extraction. The diff smoke script is
   `tests\ui_diff_smoke.py`.

Always use an isolated test profile. Do not point these scripts at a real
project repository.

### Release

1. Update `version` in `src/blender_manifest.toml` and add a matching
   `## [x.y.z] - YYYY-MM-DD` section to `CHANGELOG.md`.
2. Push a matching tag:

   ```sh
   git tag v0.1.0
   git push origin v0.1.0
   ```

The `Release` GitHub Actions workflow validates and builds the extension,
uploads the ZIP asset, and publishes a GitHub release whose description is the
matching `CHANGELOG.md` section.
