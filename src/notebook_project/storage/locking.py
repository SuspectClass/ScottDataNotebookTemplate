"""Lock or unlock every file a publication lists, and find the ones that are not locked.

Written for this project (not copied from the template). Only a place that can lock files has `set_locked` and
`is_locked` (Google Drive does, see storage/gdrive.py); for any other place these report nothing to do.
"""
from .base import Storage, StorageError
from .publication import MANIFEST, PUBLICATION, is_reserved, read_publication


def can_lock(storage: Storage) -> bool:
    return hasattr(storage, "set_locked")


def published_paths(storage: Storage) -> list[str]:
    """The files of the head publication, and the publication.json and manifest.json that describe it."""
    if storage.stat(PUBLICATION) is None or is_reserved(storage.read(PUBLICATION)):
        raise StorageError("Nothing has been published here yet, so there is nothing to lock")
    paths = [record["path"] for record in read_publication(storage)["files"]]
    return sorted({*paths, PUBLICATION, *([MANIFEST] if storage.stat(MANIFEST) else [])})


def set_locks(storage: Storage, locked: bool) -> list[str]:
    """Lock (or unlock) every published file; the paths that changed."""
    if not can_lock(storage):
        raise StorageError("This kind of location cannot lock files")
    return [path for path in published_paths(storage) if storage.set_locked(path, locked)]  # type: ignore[attr-defined]


def unlocked(storage: Storage) -> list[str]:
    """The published files that are not locked (empty for a place that cannot lock)."""
    if not can_lock(storage):
        return []
    return [path for path in published_paths(storage) if not storage.is_locked(path)]  # type: ignore[attr-defined]
