"""Undo *tree*: every operation is a node, undoing then doing something new starts a branch.

A linear undo stack throws away what you undid as soon as you do something else. Here the undone
operations stay in the tree as another branch, so any earlier state can be reached again:

* ``current`` is the node whose operation is the latest one applied (``root`` = nothing applied).
* ``undo`` moves to the parent, ``redo`` moves to a child (the most recently used one by default).
* ``route_to(node)`` lists the undo steps and redo steps that lead from the current state to any
  other node, going through their nearest common ancestor.

The tree only stores callbacks and descriptions; running them (and their errors) is the caller's job,
which tells the tree what happened with :meth:`mark_undone` / :meth:`mark_redone`.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable


@dataclass
class UndoOperation:
    description: str
    undo: Callable[[], None]
    redo: Callable[[], None] | None = None


@dataclass(eq=False)
class UndoNode:
    id: int
    description: str
    undo: Callable[[], None] | None = None
    redo: Callable[[], None] | None = None
    parent: "UndoNode | None" = None
    children: list = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)
    last_child: "UndoNode | None" = None      # the branch redo follows by default

    @property
    def can_redo(self):
        return self.redo is not None


class UndoTree:
    def __init__(self, limit: int = 50):
        self.limit = max(1, int(limit))
        self.root = UndoNode(0, "Start")
        self.current = self.root
        self._next_id = 1

    # -- recording -----------------------------------------------------------------------------
    def push(self, operation: UndoOperation) -> UndoNode:
        node = UndoNode(self._next_id, operation.description, operation.undo, operation.redo, parent=self.current)
        self._next_id += 1
        self.current.children.append(node)
        self.current.last_child = node
        self.current = node
        self._prune()
        return node

    # -- state ---------------------------------------------------------------------------------
    def peek(self):
        """The operation ``undo`` would reverse, or ``None``."""
        return self.current if self.current is not self.root else None

    def pop(self):
        """Mark the current operation as undone (it stays in the tree as a redo branch)."""
        node = self.peek()
        if node is not None:
            self.mark_undone(node)
        return node

    def mark_undone(self, node):
        if node is self.current and node.parent is not None:
            node.parent.last_child = node
            self.current = node.parent

    def mark_redone(self, node):
        if node.parent is self.current:
            self.current.last_child = node
            self.current = node

    def redo_target(self, child=None):
        if child is not None:
            return child if child.parent is self.current else None
        node = self.current.last_child
        if node is None and self.current.children:
            node = self.current.children[-1]
        return node

    @property
    def can_undo(self):
        return self.current is not self.root

    @property
    def can_redo(self):
        return bool(self.current.children)

    @property
    def next_description(self):
        return self.current.description if self.current is not self.root else None

    @property
    def redo_description(self):
        node = self.redo_target()
        return node.description if node is not None else None

    # -- navigation ----------------------------------------------------------------------------
    def _ancestors(self, node):
        chain = []
        while node is not None:
            chain.append(node)
            node = node.parent
        return chain                      # node ... root

    def route_to(self, target):
        """``(undo_nodes, redo_nodes)`` to run, in order, to go from ``current`` to ``target``."""
        up, down = self._ancestors(self.current), self._ancestors(target)
        common = next((n for n in up if n in down), self.root)
        undo_nodes = up[: up.index(common)]
        redo_nodes = list(reversed(down[: down.index(common)]))
        return undo_nodes, redo_nodes

    def nodes(self):
        """Every node except the root, oldest first."""
        found, stack = [], list(reversed(self.root.children))
        while stack:
            node = stack.pop()
            found.append(node)
            stack.extend(reversed(node.children))
        return sorted(found, key=lambda n: n.id)

    def __len__(self):
        return len(self.nodes())

    # -- bounded size --------------------------------------------------------------------------
    def _prune(self):
        while len(self) > self.limit:
            victim = min(self.root.children, key=lambda n: n.id)
            on_path = victim in self._ancestors(self.current)
            if on_path:
                # The oldest step of the active path becomes permanent: the state it produced is the
                # new "start". Branches that began before it can no longer be reached, so drop them.
                self.root.children = list(victim.children)
                for child in self.root.children:
                    child.parent = self.root
                self.root.last_child = self.current_top_branch()
                if self.current is victim:
                    self.current = self.root
            else:
                self.root.children.remove(victim)

    def current_top_branch(self):
        for node in self._ancestors(self.current):
            if node.parent is self.root:
                return node
        return None


# Backward-compatible name used by the editor before the tree existed.
OperationHistory = UndoTree
