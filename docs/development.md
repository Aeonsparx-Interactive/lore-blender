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

### Local development with script reloading

Instead of rebuilding and reinstalling the ZIP for every edit, point Blender's
extension directory at `src/` and reload scripts inside the running Blender:

1. Link this repository's `src/` into the extension directory of your Blender
   user profile (once). The link must be named `lore_for_blender`, matching
   the extension id:

   ```powershell
   # Windows (cmd): junction, no administrator rights required
   mklink /J "%APPDATA%\Blender Foundation\Blender\5.2\extensions\user_default\lore_for_blender" "<repo>\src"
   ```

   ```sh
   # macOS / Linux
   ln -s "<repo>/src" "$HOME/Library/Application Support/Blender/5.2/extensions/user_default/lore_for_blender"
   ln -s "<repo>/src" "$HOME/.config/blender/5.2/extensions/user_default/lore_for_blender"
   ```

   Blender 4.2+ reads extensions from this directory; use your installed
   Blender version in place of `5.2`. If the extension was previously
   installed from the ZIP into the same profile, remove that copy first.

2. Start Blender without `--factory-startup` and enable **Lore for Blender**
   in **Preferences > Add-ons** (only needed once).

3. Edit any file under `src/`, then press **F8** in Blender (the default
   shortcut for **Reload Scripts**; also available from **F3 > Reload
   Scripts**). Blender unregisters the add-on, re-executes `src/__init__.py`,
   which reloads every submodule in dependency order, and registers the fresh
   classes. Panel notices and status are reset because the add-on runtime is
   rebuilt.

Reloading is refused while a modal operator is running; let the current
operation finish or cancel it first. `tests/` scripts and
`src/blendiff_capture.py` run in fresh processes and pick up edits without a
reload.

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
