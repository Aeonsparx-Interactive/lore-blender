# Lore for Blender

An unofficial Blender extension for managing the currently open `.blend` file
with the installed [Epic Games Lore](https://epicgames.github.io/lore/) command
line interface.

The add-on is deliberately narrow: it works on the current, saved `.blend`
file, its working-tree status, and the repository branch that contains it. It
never pushes, merges, or rewrites history, and its own actions never delete
untracked files.

## Features

- Show the current branch, revision, and status of the current `.blend`:
  clean, modified, staged, staged with newer edits, new, deleted, or conflicted.
- Save the current session, stage only that `.blend`, and create a local Lore
  commit with a message.
- Switch to another local branch and reload the current `.blend` from it.
- Discard local Lore changes to the current `.blend` and reload the
  committed copy from the current branch.
- Detect the Lore executable on `PATH`, or from a user-selected path in the
  add-on preferences.

## Requirements

- Blender 5.2 LTS was used for development and testing (5.2.6 LTS). The
  extension manifest targets Blender 4.2 or newer.
- The Lore CLI is installed. Development and automated verification used
  `lore 0.16.0+3224`.
- The open `.blend` is saved inside a Lore working tree.

The add-on does not bundle, download, or upgrade Lore.

## Install

1. Install the extension from `dist/lore_for_blender-0.1.0.zip`:
   **Edit > Preferences > Extensions > Install from Disk**, then enable
   **Lore for Blender**.
2. Alternatively, install from a terminal:

   ```powershell
   blender --command extension install-file -r user_default -e dist\lore_for_blender-0.1.0.zip
   ```

3. Open the add-on preferences under **Edit > Preferences > Add-ons >
   Lore for Blender** and confirm that Lore was found, or select the
   executable.

You can also launch Blender with `--factory-startup` for a clean session.
Extensions remain enabled in the preference profile, so normally this is not
needed.

## Configure the Lore executable

Open **Edit > Preferences > Add-ons > Lore for Blender**.

- Leave **Lore Executable** empty to use `lore` from `PATH`.
- If `lore` is not on `PATH`, select or paste the full path to the Lore
  executable (for example `C:\Program Files\lore\lore.exe`).
- **Use PATH** clears the explicit path.
- **Test Lore CLI** runs `lore --version` and reports the result.

The preference is authoritative when set. An invalid configured path shows an
error in the add-on preferences instead of silently falling back to `PATH`.
The same error is repeated in the 3D Viewport panel with a shortcut to the
preferences.

The resolved executable and version are shown in the preferences. The add-on
inherits Blender's environment; it never stores or handles Lore credentials.

## Use

Open the `.blend`, find the sidebar in the 3D Viewport (**N**), and open the
**Lore** tab. A saved `.blend` inside a Lore working tree is required.

The panel shows:

- the current branch and revision number with a short revision hash;
- the current file's Lore state;
- a separate "Blender has unsaved changes" indicator, since Lore only knows
  what is on disk;
- controls for **Refresh Status**, **Change Branch**, **Save & Commit**, and
  **Discard Local Changes**.

New sessions load status automatically on startup, file load, and file save.
Use **Refresh Status** after another tool changes the repository.

### Save & Commit

**Save & Commit** opens a message dialog and then:

1. saves the current `.blend` if it has unsaved changes;
2. checks that this file is the only staged path;
3. stages only the current `.blend`;
4. checks the staged set again; and
5. commits with the supplied message.

Lore commits the entire staged revision; it has no per-file commit filter.
Therefore the add-on refuses to commit when another file is already staged.
The error lists the other paths, and those files' staging is left untouched.
Other dirty (unstaged) files are allowed and remain uncommitted.

The commit is local. The add-on does not push.

If nothing changed, or a merge/conflict is pending, the commit is refused.

### Change Branch

**Change Branch** lists non-archived local branches fetched from Lore. The
current branch is excluded. Switching requires:

- the current `.blend` is saved with no unsaved Blender changes;
- the current `.blend` has no local Lore changes, no conflict, and is not a
  new/untracked file.

Lore's branch switch uses its normal behavior and may contact the configured
remote to synchronize the target branch. The add-on never passes `--reset` or
`--force` and lets Lore reject other blocking repository state.

On success, Blender reloads the current `.blend` from the target branch. If
the file is not present on that branch, the old session is closed to an empty
file rather than left open at a path that now belongs to another branch.

### Discard Local Changes

**Discard Local Changes** asks for confirmation and then restores the current
file from the current branch's committed revision. If the file is staged it
is unstaged first, then reset. Unsaved Blender changes are discarded by the
reload.

It refuses:

- a file not present in the current revision (new/untracked)—new files are
  never deleted by this action;
- pending merges and unresolved conflicts.

This is a working-tree discard, not a historical `revision revert` commit.

### Operations and modal behavior

Long-running Lore operations run off Blender's main thread. While a
working-tree mutation is in progress (commit, branch switch, or discard), the
add-on uses a modal progress operator that consumes editing input until the
operation and its reload complete. These operations intentionally cannot be
cancelled halfway through; wait for Lore to finish. Read-only status refreshes
run in the background.

## Lore background service

Lore commands can optionally be carried out by a per-user background service.
The add-on treats the installed CLI as its integration boundary:

- It does not call the service's internal IPC directly.
- It does not start, stop, or own a service.
- It inherits Blender's environment and Lore's own configuration, including
  `LORE_USE_SERVICE`, `LORE_SERVICE_SOCKET`, authentication, and service
  settings.

So if commands are configured to use the service, add-on commands are carried
out there automatically. To make Blender use a running service, either enable
it in Lore's own settings, for example:

```powershell
lore service set-executable "C:\Program Files\lore\lore.exe"
lore service set-use-automatically true
```

or start Blender in an environment with the applicable variables, for example
`LORE_USE_SERVICE=1` and, when a non-default socket is used,
`LORE_SERVICE_SOCKET=<name>`.

When Lore cannot reach a service that its configuration requires, the add-on
shows an actionable error; exit code 32 is mapped to a "Lore service is
unavailable" message. Service availability is not assumed.

### Service-mode assessment

The service is an alternate execution host for the same CLI commands, not a
separate stable API. Its client/service IPC uses internal, versioned bitcode
and the client and service are expected to be compatible builds. It primarily
reuses open stores, instances, and remote connections for lower repeated-call
latency. Because the add-on already serializes its own requests, the service
does not add necessary functionality, and depending on it would add a shared
lifecycle and version-compatibility failure mode. Keeping the CLI boundary
means the add-on works identically standalone or service-backed.

Both modes were exercised during development. The service check uses a
throw-away service on its own socket and global configuration.

## Safe and intentional limitations

- Only the current saved main `.blend` is targeted. Linked libraries, other
  files, and multi-file operations are out of scope.
- Local commits only. Push, pull/fetch, merge, conflict resolution, branch
  creation/deletion, file locks, file history, and diff views are out of scope.
- The add-on does not perform Perforce-style “checkout”/locking. “Checkout and
  commit” here means save, stage, and commit the current file.
- The current file must be saved. An unsaved/untitled file cannot be committed
  or switched; save it first.
- Other staged files prevent a commit because Lore has no per-file commit
  filter.
- A branch switch is not offered while the current `.blend` has local Lore
  changes, including a new/untracked state reported by Lore.

## Lore commands used

All calls use `--json`, `--non-interactive`, and `--no-block`. Status and local
branch listing add `--local`. The add-on never passes `--force`, `--reset`, or
`--purge`.

| Action | Commands |
| --- | --- |
| Check executable | `lore --version` |
| Refresh | `lore --local status --scan -- <file>`, `lore --local branch list` |
| Commit | `lore --local status`, `lore --local status --scan -- <file>`, `lore stage -- <file>`, `lore --local status`, `lore commit -- <message>` |
| Branch | `lore branch switch -- <branch>` |
| Discard | `lore --local status --scan -- <file>`, optional `lore file unstage -- <file>`, `lore file reset -- <file>` |

The active `.blend` directory is used as the working directory, and absolute
file paths are passed to Lore. JSON event streams are parsed directly; exit
codes and Lore's structured `complete.error` are used for failure handling.

## Development

### Build and validate

Use Blender's extension command:

```powershell
blender --factory-startup --command extension validate lore_for_blender
blender --factory-startup --command extension build --source-dir lore_for_blender --output-dir dist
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

Always use an isolated test profile. Do not point these scripts at a real
project repository.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
