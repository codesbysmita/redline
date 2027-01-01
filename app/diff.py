"""Deterministic diff between two versions of a notice.

The comparison is text-block alignment over the blocks stored for each version.
No model proposes a change, and nothing is inferred: a block is added, removed
or changed, and it carries the page it sits on. The same two versions always
produce the same diff, in the same order.
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass

from .extract import Block

# Two blocks are the same block edited if they are at least this similar.
# Below it they are reported as a removal and an addition instead of an edit.
SIMILARITY_THRESHOLD = 0.5


@dataclass(frozen=True)
class Change:
    kind: str  # "added" | "removed" | "changed"
    page: int | None  # page in the newer version (None for a removal)
    old_page: int | None
    old_text: str | None
    new_text: str | None


@dataclass(frozen=True)
class Diff:
    changes: list[Change]
    unchanged_blocks: int

    @property
    def identical(self) -> bool:
        return not self.changes

    @property
    def added(self) -> int:
        return sum(1 for c in self.changes if c.kind == "added")

    @property
    def removed(self) -> int:
        return sum(1 for c in self.changes if c.kind == "removed")

    @property
    def changed(self) -> int:
        return sum(1 for c in self.changes if c.kind == "changed")


def _sort_key(change: Change) -> tuple[int, int, str]:
    page = change.page if change.page is not None else (change.old_page or 0)
    rank = {"removed": 0, "changed": 1, "added": 2}[change.kind]
    return (page, rank, change.new_text or change.old_text or "")


def _pair_replacement(old: list[Block], new: list[Block]) -> list[Change]:
    """Pair removed and added blocks that look like the same block, edited."""
    candidates: list[tuple[float, int, int]] = []
    for i, old_block in enumerate(old):
        for j, new_block in enumerate(new):
            ratio = difflib.SequenceMatcher(
                a=old_block.key, b=new_block.key, autojunk=False
            ).ratio()
            if ratio >= SIMILARITY_THRESHOLD:
                candidates.append((ratio, i, j))
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))

    changes: list[Change] = []
    used_old: set[int] = set()
    used_new: set[int] = set()
    for _ratio, i, j in candidates:
        if i in used_old or j in used_new:
            continue
        used_old.add(i)
        used_new.add(j)
        old_block, new_block = old[i], new[j]
        changes.append(
            Change(
                kind="changed",
                page=new_block.page,
                old_page=old_block.page,
                old_text=old_block.text,
                new_text=new_block.text,
            )
        )
    for i, old_block in enumerate(old):
        if i not in used_old:
            changes.append(
                Change(
                    kind="removed",
                    page=None,
                    old_page=old_block.page,
                    old_text=old_block.text,
                    new_text=None,
                )
            )
    for j, new_block in enumerate(new):
        if j not in used_new:
            changes.append(
                Change(
                    kind="added",
                    page=new_block.page,
                    old_page=None,
                    old_text=None,
                    new_text=new_block.text,
                )
            )
    return changes


def diff_blocks(old: list[Block], new: list[Block]) -> Diff:
    matcher = difflib.SequenceMatcher(
        a=[b.key for b in old], b=[b.key for b in new], autojunk=False
    )
    changes: list[Change] = []
    unchanged = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            unchanged += i2 - i1
        elif tag == "delete":
            for block in old[i1:i2]:
                changes.append(
                    Change("removed", None, block.page, block.text, None)
                )
        elif tag == "insert":
            for block in new[j1:j2]:
                changes.append(Change("added", block.page, None, None, block.text))
        else:  # replace
            changes.extend(_pair_replacement(old[i1:i2], new[j1:j2]))

    changes.sort(key=_sort_key)
    return Diff(changes=changes, unchanged_blocks=unchanged)
