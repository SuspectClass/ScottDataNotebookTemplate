"""Lock or unlock every file a publication lists, and find the ones that are not locked.

Written for this project (not copied from the template). Only a place that can lock files has `set_locked` and
`is_locked` (Google Drive does, see storage/gdrive.py); for any other place these report nothing to do.
"""
from collections.abc import Iterable

from .base import Storage, StorageError
from .publication import MANIFEST, PUBLICATION, is_reserved, read_publication


def can_lock(storage: Storage) -> bool:
    return hasattr(storage, "set_locked")


def published_paths(storage: Storage, copies: Iterable[str] = ()) -> list[str]:
    """The files of the head publication, the publication.json and manifest.json that describe it, and those of
    `copies` (a location's extra names for published files) that are there."""
    if storage.stat(PUBLICATION) is None or is_reserved(storage.read(PUBLICATION)):
        raise StorageError("Nothing has been published here yet, so there is nothing to lock")
    paths = [record["path"] for record in read_publication(storage)["files"]]
    return sorted({*paths, PUBLICATION, *(name for name in (MANIFEST, *copies) if storage.stat(name))})


def set_locks(storage: Storage, locked: bool, copies: Iterable[str] = ()) -> list[str]:
    """Lock (or unlock) every published file; the paths that changed."""
    if not can_lock(storage):
        raise StorageError("This kind of location cannot lock files")
    return [path for path in published_paths(storage, copies) if storage.set_locked(path, locked)]  # type: ignore[attr-defined]


def unlocked(storage: Storage, copies: Iterable[str] = ()) -> list[str]:
    """The published files that are not locked (empty for a place that cannot lock)."""
    if not can_lock(storage):
        return []
    return [path for path in published_paths(storage, copies) if not storage.is_locked(path)]  # type: ignore[attr-defined]
