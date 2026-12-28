# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
