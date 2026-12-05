"""Record which inputs of a run sit in a directory marked as holding unredacted data.

A directory that holds unredacted data carries a marker file named ``.unredacted``
(its content is only a note to people). A run records which of its inputs sit in or
below a marked directory, following symlinks, as ``unredacted_inputs`` in its manifest.
This template has no publishing step: whatever publishes a run should refuse one whose
list is not empty. Directories without a marker are not checked, so the marker must be
placed deliberately; reports with no unredacted data need nothing.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

MARKER = ".unredacted"


def marked_directory(path: Path, cache: dict[Path, Path | None] | None = None) -> Path | None:
    """The nearest directory at or above `path` (symlinks resolved) that holds the marker."""
    seen = cache if cache is not None else {}
    resolved = path.resolve()
    start = resolved if resolved.is_dir() else resolved.parent
    visited: list[Path] = []
    found: Path | None = None
    for directory in (start, *start.parents):
        if directory in seen:
            found = seen[directory]
            break
        visited.append(directory)
        if (directory / MARKER).exists():
            found = directory
            break
    for directory in visited:
        seen[directory] = found
    return found


def unredacted_inputs(paths: Iterable[Path], *, relative_to: Path) -> list[str]:
    """Names (relative to `relative_to`) of the inputs that sit under a marked directory."""
    cache: dict[Path, Path | None] = {}
    return sorted(path.relative_to(relative_to).as_posix() for path in paths
                  if marked_directory(path, cache) is not None)
