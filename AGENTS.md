# Waydock project guidance

This file records established project preferences. Follow newer user instructions when they change these decisions.
Check the source and README for current implementation details; this is not a changelog or task backlog.

## Scope and approach

- Waydock is a small Python/PySide6 companion for OBS on Wayland, where OBS's custom browser docks are unavailable.
  X11 compatibility is not a project goal. The owner develops and tests on CachyOS with KDE Plasma.
- Keep changes focused and proportionate. Avoid speculative features, broad refactors, generic frameworks, and
  elaborate dependency-auditing or license-collection machinery. The project may become unnecessary when OBS gains
  working Wayland browser docks.
- Keep account-specific URLs and credentials configurable; do not hardcode personal Twitch popouts or session data.
- Preserve the user's handwritten README disclaimers and other local edits.
- When a change affects user-facing behavior, settings, defaults, or workflows, review the README, help text,
  and hover tooltips. Update any affected text in the same change.

## README audience and structure

- Write for people browsing the repository and using Waydock: purpose, features, requirements, getting started,
  concepts, settings, hotkeys and practical desktop behavior come first.
- Explain both dashboard toggle modes and the second-monitor use case: reveal another window behind Waydock while
  keeping a game focused on the main monitor.
- Put License at the end of the user-facing material, immediately before Building and Testing.
- Put source-running, building, tests, generated files and advanced command-line instructions under that final
  section. Keep maintainer release procedures, Git walkthroughs and Actions billing discussions out of the README.

## Implementation and verification

- Main application: `waydock.py`; portal shortcuts: `global_shortcuts.py`; stream timing: `obs_uptime.py`;
  Plasma window control: `plasma_toggle.py`. Read the relevant code before changing behavior.
- Global shortcuts use the XDG GlobalShortcuts portal wherever supported. Only the optional Plasma minimize/restore
  mode depends on KWin; the default Hide window mode remains available on other desktops.
- Plasma minimize/restore has been confirmed working by the owner. Previous transparency attempts failed on the
  real desktop and caused stale or corrupted rendering. Do not revive opacity/native-surface tricks as an assumed
  fix. The Accept focus → Force → No rule also prevents typing, so it is not equivalent to restoring without focus.
- Preserve correct uptime for both regular and Enhanced Broadcasting streams; OBS can report multiplied duration.
- Use focused verification. Offscreen tests and virtual-compositor tests do not establish that focus or rendering
  works on the user's actual desktop. State exactly what was tested and what still needs user testing.

## Builds and dependencies

- Publish source-only releases. Keep the local AppImage script simple for personal builds. Do not upload
  AppImages as release assets or public CI artifacts.
- `VERSION` in `waydock.py` is the canonical application version. Keep runtime dependency pins in
  `requirements.txt` and review the README requirements when updating them.
- Keep generated outputs and build environments out of Git. The build script regenerates them; see `.gitignore`.
- The user has been handling commits, pushes and release publishing. Prepare reviewable changes and explain Git or
  workflow steps when helpful; do not infer a request to publish from a request to edit code or documentation.
