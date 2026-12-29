"""Storage-host interface: named locations that hold files, with version history.

A backend (local directory, Google Drive, S3, ...) implements `Storage`. Callers
never see backend specifics: they list, read, write, and ask for versions.

Design rules, learned from the Drive spike:

* Writing to an existing path creates a NEW VERSION of the same object; the entry's
  ``id`` stays the same so URLs stay stable.
* Writing identical bytes still creates a new version on some hosts. Callers that
  want to avoid history churn compare first (see `Entry.matches`).
* Hosts differ in the hash they report (Drive: md5, local: sha256), so entries carry
  a ``hashes`` mapping and callers only rely on what is present.
* Restoring an old version creates a new head version with the old content; the
  history is never rewritten.
"""

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

VERSIONS_DIR = ".versions"  # reserved name; local history lives here


class StorageError(Exception):
    """Base class for storage failures."""


class NotFound(StorageError):
    """The path or version does not exist."""


class StorageAuthError(StorageError):
    """Not signed in to the storage host, or the sign-in has expired or does not allow this."""


class LocationError(StorageError):
    """The location is unknown, misconfigured, or has nothing published."""


class NothingPublished(LocationError):
    """The location is readable but holds no publication yet."""


class VersioningUnsupported(StorageError):
    """The backend keeps no version history."""


class InvalidPath(StorageError, ValueError):
    """The path is not a safe, relative, slash-separated path."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def md5_hex(data: bytes) -> str:
    return hashlib.md5(data, usedforsecurity=False).hexdigest()


HASHERS: dict[str, Callable[[bytes], str]] = {"sha256": sha256_hex, "md5": md5_hex}


def normalize_path(path: str) -> str:
    """Return `path` if it is a safe relative path, else raise InvalidPath."""
    if not path or path.startswith("/") or "\\" in path or "\0" in path:
        raise InvalidPath(f"Invalid storage path: {path!r}")
    parts = path.split("/")
    if any(part in ("", ".", "..", VERSIONS_DIR) for part in parts):
        raise InvalidPath(f"Invalid storage path: {path!r}")
    return path


@dataclass(frozen=True)
class Entry:
    """A file at its current (head) version."""

    path: str
    size: int
    hashes: Mapping[str, str] = field(default_factory=dict)
    id: str = ""
    version: str = ""

    def matches(self, data: bytes) -> bool:
        """True only if a hash this entry reports matches `data` (unknown means no)."""
        for algorithm, digest in self.hashes.items():
            hasher = HASHERS.get(algorithm)
            if hasher is not None:
                return hasher(data) == digest
        return False


@dataclass(frozen=True)
class Version:
    """One point in a file's history."""

    id: str
    created: str  # ISO 8601, UTC
    size: int
    hashes: Mapping[str, str] = field(default_factory=dict)
    pinned: bool = False


class Storage(ABC):
    """A location that holds files. Paths are relative and slash-separated."""

    # Subset of: "versioning", "stable_ids", "public_read", "write".
    capabilities: frozenset[str]
    assigns_ids_on_create = True  # the store gives a file its id (and so its address) only when the file is created

    @abstractmethod
    def entries(self, prefix: str = "") -> list[Entry]:
        """Entries at or below `prefix` (a path or directory); empty means all."""

    def download_url(self, file_id: str) -> str | None:
        """Where the file with this id can be downloaded without signing in (once it is shared), if there is such a place.
        Used as a template too: `{id}` stands for any file's id and is left in the answer."""
        return None

    def reference(self, file_id: str) -> str | None:
        """What the reproduce script is given to find the file with this id: its `download_url` unless a place has a
        shorter name for it."""
        return self.download_url(file_id)

    def stat(self, path: str) -> Entry | None:
        path = normalize_path(path)
        return next((entry for entry in self.entries(path) if entry.path == path), None)

    @abstractmethod
    def read(self, path: str, version: str | None = None) -> bytes:
        """The head content, or the content of `version`. Raises NotFound."""

    @abstractmethod
    def write(self, path: str, data: bytes, *, pin: bool = False) -> Entry:
        """Create or update `path`; an update is a new version with the same id.

        With `pin`, ask the backend to keep that version from expiring.
        """

    @abstractmethod
    def delete(self, path: str) -> None:
        """Remove the file and its history. Raises NotFound."""

    def versions(self, path: str) -> list[Version]:
        """History, oldest first."""
        raise VersioningUnsupported(f"{type(self).__name__} keeps no version history")

    def pin(self, path: str, version: str) -> None:
        raise VersioningUnsupported(f"{type(self).__name__} keeps no version history")

    def restore(self, path: str, version: str, *, pin: bool = True) -> Entry:
        """Make `version` the head by writing its content as a new version.

        Backends with a native restore may override; this works wherever old
        content can be read (the Drive approach: download, then re-upload).
        """
        data = self.read(path, version)
        return self.write(path, data, pin=pin)
