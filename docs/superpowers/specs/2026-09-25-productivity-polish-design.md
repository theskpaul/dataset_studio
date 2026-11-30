# Productivity Polish Design

## Goal

Reduce avoidable disk writes and add a coherent, configurable interaction layer: smooth lightweight transitions, a keyboard-shortcut mapper, and complete theme-aware icons for global menu actions.

## Constraints

- Preserve existing filesystem safety, explicit-save semantics, and action behavior.
- Never delay or block user input with animation.
- Use existing Qt actions as the single source of truth for menus, toolbar buttons, and shortcuts.
- Persist settings through one debounced settings writer; explicit shutdown flushes pending writes.
- Respect reduced-motion preferences by disabling nonessential transitions.

## Design

### Disk writes

Add a small `SettingsWriteQueue` owned by the main window. `setValue` updates the in-memory `QSettings` immediately, while `sync()` is debounced (default 400 ms) and coalesced. High-frequency UI changes such as sliders, splitters, and font controls therefore produce one write burst. Existing file-content writes remain immediate and atomic. Shutdown flushes the queue.

### Actions and shortcuts

Create an action registry from the existing global `QAction` objects, with stable IDs, labels, default shortcuts, and categories. A `ShortcutMapperDialog` lists actions, captures a `QKeySequence`, validates conflicts, supports clear/reset, and saves mappings under `shortcuts/<action-id>`. Applying a mapping updates the same action object used by every menu and toolbar surface.

### Icons

Centralize action icon creation in an icon map with theme name plus Qt standard fallback. Every actionable global-menu item gets an icon, including currently uniconized import, reload, caption, scaling, rename/delete, batch actions, settings, and Help items. Separators and disabled placeholders remain uniconized.

### Motion

Add a single motion-duration helper for short `QPropertyAnimation` transitions. It first honors Qt/platform reduced-effects and animation hints; where the platform exposes no numeric animation speed, it uses a bounded application fallback. Use it only for panel visibility/stack changes and refresh affordances; do not animate data-model resets, destructive operations, or startup.

### File change detection

Use file metadata (`mtime_ns`, size, and existence) as the normal refresh signature. Compute SHA-256 only when metadata is unchanged but a refresh is otherwise ambiguous, or when an operation explicitly needs content identity. Never hash every dataset file on every polling interval.

### Icon themes

Use `QIcon.fromTheme()` as the primary icon source so the active desktop icon theme controls the application. Keep Qt standard-pixmap fallbacks for missing theme names. Rebuild action icons when the application palette/theme is changed and on the next launch after a desktop theme change.

## Testing

- Pure tests for write coalescing and shortcut conflict detection.
- Source/Qt tests that every registered global action receives an icon and a stable ID.
- Dialog tests for shortcut capture, duplicate rejection, clear/reset, and persistence.
- Motion tests verify zero-duration behavior when reduced motion is enabled.
- Full regression suite plus compile checks.
