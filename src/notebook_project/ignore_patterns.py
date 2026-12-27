"""Files that are never part of a run's outputs, whatever lists the files of a run.

One list, so that sealing a run, copying it into its output folder, checking that folder,
capturing or comparing a snapshot, publishing, and matching input patterns all agree on which files count. Add a pattern here to
leave a kind of file out everywhere.

These are written by the operating system, not by the report: macOS puts a `.DS_Store`
in a folder the Finder has opened, and stores a file's extended attributes in an AppleDouble
`._<name>` file next to it on a volume that cannot hold them (FAT, exFAT, some network shares).
A `._` file is not text, so it must not be sealed, published or read as a table.

Imports nothing from this package, so any module may use it.
"""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

IGNORE_PATTERNS: tuple[str, ...] = (".DS_Store", "._*")  # matched against a file's name, not its folder


def matches_ignore_patterns(path: Path | str) -> bool:
    """Whether a file's name matches one of `IGNORE_PATTERNS`."""
    name = Path(path).name
    return any(fnmatchcase(name, pattern) for pattern in IGNORE_PATTERNS)


def ignored_files(directory: Path) -> list[str]:
    """The files under `directory` that match, as paths relative to it, so a caller can say what it left out."""
    return sorted(path.relative_to(directory).as_posix() for path in directory.rglob("*")
                  if path.is_file() and matches_ignore_patterns(path))
