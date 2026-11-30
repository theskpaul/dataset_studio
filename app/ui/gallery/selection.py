from __future__ import annotations


class SelectionController:
    """Single authoritative source of truth for Browse gallery selection.

    Qt's ``QItemSelectionModel`` is used only as a *visual* mirror of this
    state (see ``JustifiedGalleryView._sync_selection_model``). Every actual
    selection decision - plain click, Ctrl-toggle, Shift-range, rubber-band
    drag, right-click - is decided here, in one place, using row indices.
    Nothing else in the application should mutate selection state directly;
    mouse/keyboard handlers in the view should translate input events into
    calls on this controller and then mirror the result into Qt.

    ``anchor`` is the explicit Shift-click reference point. It is a plain
    integer (or ``None``), never derived from Qt's current index, the
    minimum/maximum selected row, or any other incidental signal - so range
    selection is deterministic regardless of click order.
    """

    def __init__(self):
        self._selected: set[int] = set()
        self._anchor: int | None = None

    # ------------------------------------------------------------------
    # Queries
    # ------------------------------------------------------------------
    def selected(self) -> set[int]:
        """Return a copy of the selected row set."""
        return set(self._selected)

    def sorted_rows(self) -> list[int]:
        return sorted(self._selected)

    def is_selected(self, row: int) -> bool:
        return row in self._selected

    @property
    def anchor(self) -> int | None:
        return self._anchor

    def sync_from_qt(self, rows: set[int]):
        """Absorb a selection change that originated in Qt itself.

        Used only for interactions this view does not otherwise intercept
        (e.g. keyboard navigation handled by the base QAbstractItemView).
        The anchor is intentionally left untouched here - only an explicit
        click or Shift-click gesture should move the Shift anchor.
        """
        self._selected = set(rows)

    def replace(self, rows: set[int]):
        self._selected = set(rows)

    def union(self, rows: set[int]):
        self._selected |= set(rows)

    def symmetric_difference(self, rows: set[int]):
        self._selected ^= set(rows)

    def prune(self, count: int):
        """Drop rows/anchor left dangling after a model reset or re-filter."""
        if count <= 0:
            self._selected.clear()
            self._anchor = None
            return
        self._selected = {r for r in self._selected if 0 <= r < count}
        if self._anchor is not None and not (0 <= self._anchor < count):
            self._anchor = None

    # ------------------------------------------------------------------
    # Mutations - each corresponds to one required Browse gesture
    # ------------------------------------------------------------------
    def clear(self, reset_anchor: bool = True):
        self._selected.clear()
        if reset_anchor:
            self._anchor = None

    def select_single(self, row: int):
        """Plain click on an item: replace selection, set new anchor."""
        self._selected = {row}
        self._anchor = row

    def toggle(self, row: int):
        """Ctrl-click: toggle exactly this item. Never a range operation."""
        if row in self._selected:
            self._selected.discard(row)
        else:
            self._selected.add(row)
        self._anchor = row

    def select_range(self, row: int, additive: bool = False):
        """Shift-click: contiguous range from the explicit anchor to row.

        The range is always computed from ``anchor`` to ``row`` - never from
        min/max of the current selection or Qt's current index - so it is
        correct in both click directions. ``additive`` (Shift+Ctrl) unions
        the range into the existing selection instead of replacing it, which
        is the common "extend selection" file-manager convention. The anchor
        moves to ``row`` afterwards, matching a plain click.
        """
        if self._anchor is None:
            self.select_single(row)
            return
        lo, hi = sorted((self._anchor, row))
        rng = set(range(lo, hi + 1))
        self._selected = (self._selected | rng) if additive else rng
        self._anchor = row

    def context_click(self, row: int) -> bool:
        """Right-click on ``row``.

        If ``row`` is already part of the selection, the whole selection is
        left untouched - the context menu must act on every selected item.
        If ``row`` is outside the current selection, it becomes the sole
        selection (also updating the anchor), matching normal file-manager
        behavior. Returns True if the selection actually changed.
        """
        if row in self._selected:
            return False
        self.select_single(row)
        return True

    def begin_box(self, additive: bool) -> set[int]:
        """Start a rubber-band drag; return the base set hits are layered on.

        ``additive`` covers both Ctrl-drag and Shift-drag: this project does
        not distinguish the two for rubber-band selection (both "add to the
        existing selection" rather than replace it), which matches common
        file-manager rubber-band conventions. Without a modifier, the
        existing selection is cleared immediately so the drag rectangle
        starts from empty, as in a normal file manager.
        """
        base = set(self._selected) if additive else set()
        if not additive:
            self._selected = set()
        return base

    def apply_box(self, base: set[int], hits: set[int]):
        """Commit the rows a rubber-band rectangle currently intersects.

        Called on every mouse-move (for live visual feedback) and once more,
        authoritatively, on mouse-release. Because this is the only place a
        drag ever writes to selection state, there is no second selection
        pass for Qt to run afterward and no risk of the release collapsing
        the selection to a single item.
        """
        self._selected = base | hits
        if hits:
            self._anchor = max(hits)
