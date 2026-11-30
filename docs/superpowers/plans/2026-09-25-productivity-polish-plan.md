# Productivity Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Reduce redundant disk writes and add configurable motion, keyboard shortcut mapping, and complete global-menu icon coverage.

**Architecture:** Centralize settings flushing, action metadata, icons, and motion policy in small reusable helpers. Existing QActions remain the shared behavior objects.

**Tech Stack:** Python, PySide6, QSettings, QAction, QPropertyAnimation, pytest.

**Spec:** `docs/superpowers/specs/2026-09-25-productivity-polish-design.md`

## Global Constraints

- Preserve atomic content writes and explicit-save behavior.
- Debounce settings synchronization at 400 ms and flush on shutdown.
- Keep animations short, cancellable, and disabled for reduced motion.
- Prefer Qt/platform animation hints; use a bounded fallback when no numeric system speed is available.
- Use metadata signatures first and SHA-256 only for ambiguous/explicit identity checks.
- Prefer `QIcon.fromTheme()` and rebuild icons after theme changes.
- Shortcut conflicts must be rejected before persistence.

## Review Focus

- Rapid slider/splitter changes must not trigger one disk sync per event.
- Two actions must never silently share a shortcut.
- Every global actionable menu item must have an icon and fallback.
- Closing the app must flush pending settings.
- Reduced-motion users must not receive nonessential animations.

### Task 1: Settings write queue

**Files:** Create `app/settings_write_queue.py`; modify `app/main_window.py`, `app/windows/mixins/settings.py`, and high-frequency settings callers; test `tests/test_settings_write_queue.py`.

- Write failing coalescing/flush tests.
- Implement the queue and route settings-only sync calls through it.
- Flush on close and verify existing settings behavior.

### Task 2: Action registry and shortcut mapper

**Files:** Create `app/action_registry.py` and `app/shortcut_mapper.py`; modify `app/windows/mixins/appearance.py`, `app/main_window.py`; test `tests/test_shortcut_mapper.py`.

- Register existing QActions with stable IDs and defaults.
- Add mapper dialog with capture, conflict validation, clear/reset, and persistence.
- Add a Settings entry and apply mappings at startup.

### Task 3: Global menu icon coverage

**Files:** Modify `app/windows/mixins/appearance.py`; test `tests/test_menu_icons.py`.

- Centralize theme/fallback icon lookup.
- Assign icons to all actionable global menu items, including dynamic history/group items where applicable.
- Verify menu and toolbar reuse the same icon-bearing actions.

### Task 4: Motion policy

**Files:** Create `app/motion.py`; modify `app/main_window.py` and selected panel transitions; test `tests/test_motion_policy.py`.

- Add duration/reduced-motion handling based on Qt/platform hints, with a bounded fallback.
- Implement cancellable helper animations.
- Apply only to noncritical visibility transitions and verify zero-duration mode.

### Task 5: Verification

- Run compile checks and the focused tests.
- Run the full test suite in the project environment.
- Review the requirements checklist and update the changelog.
