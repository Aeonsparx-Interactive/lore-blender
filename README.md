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
- Sync the Lore view for missing relative linked libraries: add the
  repository-relative paths of missing `//` library links to the workspace's
  view filter, run `lore sync --view`, and reload the `.blend`. Absolute
  library paths are ignored.
- Diff a selected Lore revision against the current scene using the optional
  [BlenDiff](https://extensions.blender.org/add-ons/blendiff/) add-on. The
  diff/revision picker is disabled unless a supported BlenDiff version is
  installed and enabled (see Requirements).
- Save & Commit stamps persistent BlenDiff object identities into the saved
  `.blend` when a supported BlenDiff is available, so later BlenDiff snapshots
  can follow renamed objects. Diffing itself never stamps or modifies the
  `.blend`.
- Detect the Lore executable on `PATH`, or from a user-selected path in the
  add-on preferences.

## Requirements

- Blender 4.2 or newer.
- The Lore CLI is installed. Development and automated verification used
  `lore 0.16.0+3224`.
- Optional, for **Diff Revision**: the BlenDiff add-on version
  `>=0.9.0,<0.10.0`, installed and enabled from Blender's Extensions
  preferences. The add-on does not bundle, install, or upgrade BlenDiff; when
  it is missing or outside this version range, revision diff controls are
  disabled.

The add-on does not bundle, download, or upgrade Lore.

## Install

1. Download `lore_for_blender-0.1.0.zip` from
   [Releases](https://github.com/Aeonsparx-Interactive/lore-blender/releases),
   then use **Edit > Preferences > Extensions > Install from Disk** and enable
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
- controls for **Refresh Status**, **Sync View for Missing Libraries**,
  **Change Branch**, **Save & Commit**, **Discard Local Changes**, and
  **Diff Revision**.

New sessions load status automatically on startup, file load, and file save.
Use **Refresh Status** after another tool changes the repository.

**Sync View for Missing Libraries** runs in the background while Blender stays
usable: the panel shows a native progress bar driven by Lore's sync events,
and the operation can be watched without blocking the viewport. It also adds
each linked library's repository folder to the view as a whole (`!/folder/`),
so textures and other files kept beside the library (for example a `textures/`
subfolder) are materialized together in a single sync, without opening the
library in another Blender process. A missing library directly in the
repository root is added as an individual file because re-including the root
would defeat the view filter. When the sync finishes, the current `.blend` is
reloaded so the newly materialized libraries and textures load. If you make
unsaved changes while it runs, the automatic reload is skipped and the notice
tells you to reload the file yourself, so those edits are not discarded.
While the sync runs, the panel shows a **Cancel Sync View** button; cancelling
stops Lore early (run the action again to finish partial changes). The sidebar
notice is kept to a short summary, while the detailed list of added view rules
or still-missing paths is written to Blender's Info editor instead of flooding
the panel.

### Diff a revision

With a supported BlenDiff add-on enabled, **Diff Revision** opens a revision
picker for the current `.blend`. The selected Lore revision is extracted to a
temporary `.blendiffcache` file beside the working copy (so relative `//`
libraries resolve), read in a background Blender process, and compared with
the current Blender scene, including unsaved changes. BlenDiff writes the
resulting HTML report outside the Lore working tree; the add-on opens it in
the default browser unless **Open HTML Report** is cleared.

- Add `*.blendiffcache` to the repository's `.loreignore` (or the local
  `.lore/ignore`) so an interrupted diff never leaves an untracked file in
  Lore status.
- The temporary revision file is deleted after the diff.
- Relative linked libraries are loaded from the current working copy, not
  from the selected revision.
- Historical revisions committed before BlenDiff identities were stamped have
  no `_blendiff_id` properties, so BlenDiff matches their objects by exact
  name; renames across those revisions appear as a removal plus an addition.
  Revisions committed with **Save & Commit** while a supported BlenDiff is
  enabled carry the stamped identities.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
