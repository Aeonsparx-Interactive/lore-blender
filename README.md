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
- Detect the Lore executable on `PATH`, or from a user-selected path in the
  add-on preferences.

## Requirements

- Blender 4.2 or newer.
- The Lore CLI is installed. Development and automated verification used
  `lore 0.16.0+3224`.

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
  **Change Branch**, **Save & Commit**, and **Discard Local Changes**.

New sessions load status automatically on startup, file load, and file save.
Use **Refresh Status** after another tool changes the repository.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
