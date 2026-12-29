# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.2.0] - 2026-12-29

### Added

- **Diff Revision** action: compare a selected Lore revision of the current
  `.blend` with the current Blender scene (including unsaved changes) using
  the optional BlenDiff add-on, and write its HTML report outside the Lore
  working tree.
- **Diff Revision** is disabled when BlenDiff is not installed or does not
  satisfy the supported version range `>=0.9.0,<0.10.0`.
- **Save & Commit** stamps persistent BlenDiff object identities into the
  saved `.blend` when a supported BlenDiff is available; diffing itself never
  stamps or modifies the file.
- Revision history for the current `.blend` is loaded with the Lore status
  refresh when BlenDiff is available.

## [0.1.0] - 2026-12-28

### Added

- 3D Viewport **Lore** panel showing the current branch, revision, and status
  of the open `.blend` file.
- **Save & Commit** action that saves the current session, stages only the
  `.blend`, and creates a local Lore commit.
- **Change Branch** action that switches to another local branch and reloads
  the `.blend`.
- **Discard Local Changes** action that restores the committed `.blend` from
  the current branch and reloads it.
- **Sync View for Missing Libraries** action that adds missing relative (`//`)
  linked library paths to the Lore view filter, runs `lore sync --view`, and
  reloads the `.blend`.
- Add-on preferences to detect the Lore executable on `PATH` or use a
  user-selected path, with a **Test Lore CLI** check.
- Blender extension manifest supporting Blender 4.2 and newer.
