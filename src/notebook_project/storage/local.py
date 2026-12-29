"""Storage on a local directory (also any mounted drive).

The head of every file is an ordinary file, so a location can be browsed and copied
with normal tools. Version history lives beside it under ``.versions/<path>/``:
one content file per version (``v1``, ``v2``, ...) plus ``index.json``. This lets
tests and offline use exercise the full versioning interface.

Edits made to a head file outside this class are not tracked; the next write
records a new version from the stored index.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from ..config import location_base
from civic_notebook_tools.project.ignore_patterns import matches_ignore_patterns
from .base import (
    VERSIONS_DIR,
    Entry,
    LocationError,
    NothingPublished,
    NotFound,
    Storage,
    Version,
    VersioningUnsupported,
    normalize_path,
    sha256_hex,
)

_TMP_MARK = ".tmp-"


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f"{path.name}{_TMP_MARK}{os.getpid()}")
    temporary.write_bytes(data)
    os.replace(temporary, path)


class LocalStorage(Storage):
    assigns_ids_on_create = False  # a file's id is its path, so its address is known before it exists

    def __init__(self, root: Path | str, *, versioned: bool = True,
                 clock: Callable[[], datetime] = _utc_now) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.versioned = versioned
        self._clock = clock
        self.capabilities = frozenset({"stable_ids", "write"} | ({"versioning"} if versioned else set()))

    def download_url(self, file_id: str) -> str:
        """The file's `file://` URL: curl and the reproduce script read it, from this computer, a shared drive or a
        USB stick. A file's id here is its path."""
        return self.root.resolve().as_uri() + "/" + quote(file_id, safe="/{}")

    # -- paths and index ------------------------------------------------------

    def _head(self, path: str) -> Path:
        return self.root / normalize_path(path)

    def _history_dir(self, path: str) -> Path:
        return self.root / VERSIONS_DIR / normalize_path(path)

    def _index(self, path: str) -> list[dict[str, Any]]:
        index_file = self._history_dir(path) / "index.json"
        if index_file.is_file():
            records: list[dict[str, Any]] = json.loads(index_file.read_text(encoding="utf-8"))
            return records
        head = self._head(path)
        if not head.is_file():
            return []
        data = head.read_bytes()  # a file placed here without history: adopt it as v1
        created = datetime.fromtimestamp(head.stat().st_mtime, timezone.utc).isoformat()
        return [{"id": "v1", "created": created, "size": len(data),
                 "sha256": sha256_hex(data), "pinned": False, "adopted": True}]

    def _save_index(self, path: str, records: list[dict[str, Any]]) -> None:
        _atomic_write(self._history_dir(path) / "index.json",
                      (json.dumps(records, indent=2) + "\n").encode("utf-8"))

    def _entry(self, path: str, records: list[dict[str, Any]]) -> Entry:
        head = records[-1]
        return Entry(path=path, size=head["size"], hashes={"sha256": head["sha256"]},
                     id=path, version=head["id"])

    # -- Storage --------------------------------------------------------------

    def entries(self, prefix: str = "") -> list[Entry]:
        prefix = prefix.strip("/")
        if prefix:
            normalize_path(prefix)
        entries: list[Entry] = []
        for file in sorted(self.root.rglob("*")):
            relative = file.relative_to(self.root).as_posix()
            if (not file.is_file() or relative.split("/")[0] == VERSIONS_DIR or _TMP_MARK in file.name
                    or matches_ignore_patterns(file)):
                continue
            if prefix and relative != prefix and not relative.startswith(prefix + "/"):
                continue
            records = self._index(relative)
            if records:
                entries.append(self._entry(relative, records))
        return entries

    def stat(self, path: str) -> Entry | None:
        records = self._index(path)
        return self._entry(path, records) if records else None

    def read(self, path: str, version: str | None = None) -> bytes:
        if version is None:
            head = self._head(path)
            if not head.is_file():
                raise NotFound(path)
            return head.read_bytes()
        if not self.versioned:
            raise VersioningUnsupported("this location keeps no version history")
        stored = self._history_dir(path) / normalize_path(version)
        if stored.is_file():
            return stored.read_bytes()
        adopted = [r for r in self._index(path) if r["id"] == version and r.get("adopted")]
        if adopted:
            return self._head(path).read_bytes()
        raise NotFound(f"{path} version {version}")

    def write(self, path: str, data: bytes, *, pin: bool = False) -> Entry:
        head = self._head(path)
        digest = sha256_hex(data)
        if not self.versioned:
            _atomic_write(head, data)
            return Entry(path=path, size=len(data), hashes={"sha256": digest}, id=path, version=digest[:16])
        records = self._index(path)
        if records and records[-1].get("adopted"):
            # Preserve the adopted head as a real version before it is replaced.
            _atomic_write(self._history_dir(path) / records[-1]["id"], head.read_bytes())
            records[-1].pop("adopted")
        number = max((int(r["id"][1:]) for r in records), default=0) + 1
        version = f"v{number}"
        _atomic_write(self._history_dir(path) / version, data)
        _atomic_write(head, data)
        records.append({"id": version, "created": self._clock().isoformat(), "size": len(data),
                        "sha256": digest, "pinned": pin})
        self._save_index(path, records)
        return self._entry(path, records)

    def delete(self, path: str) -> None:
        head = self._head(path)
        if not head.is_file():
            raise NotFound(path)
        head.unlink()
        history = self._history_dir(path)
        shutil.rmtree(history, ignore_errors=True)
        for leftover in (head.parent, history.parent):
            self._prune_empty(leftover)

    def _prune_empty(self, directory: Path) -> None:
        """Remove `directory` and its empty parents, never the root or the history root."""
        stop = {self.root, self.root / VERSIONS_DIR}
        for candidate in (directory, *directory.parents):
            if candidate in stop or not candidate.is_dir() or any(candidate.iterdir()):
                break
            candidate.rmdir()

    def versions(self, path: str) -> list[Version]:
        if not self.versioned:
            raise VersioningUnsupported("this location keeps no version history")
        records = self._index(path)
        if not records:
            raise NotFound(path)
        return [Version(id=r["id"], created=r["created"], size=r["size"],
                        hashes={"sha256": r["sha256"]}, pinned=bool(r.get("pinned")))
                for r in records]

    def pin(self, path: str, version: str) -> None:
        if not self.versioned:
            raise VersioningUnsupported("this location keeps no version history")
        records = self._index(path)
        for record in records:
            if record["id"] == version:
                record["pinned"] = True
                self._save_index(path, records)
                return
        raise NotFound(f"{path} version {version}")


# -- locations ------------------------------------------------------------------


def parse_url(url: str) -> str | None:
    """The folder in a local url (a plain or `path:` path); None for another host's url, like `s3:...`."""
    if url.startswith("path:") or Path(url).is_absolute() or ":" not in url:
        return url.removeprefix("path:")
    return None


def _folder(ref: str, project_root: Path) -> Path:
    """A relative folder is measured from the project root like a report's `input_root`: from the main checkout's
    when it leaves the project (`../published`), so a worktree shares it."""
    folder = Path(ref).expanduser()
    return (location_base(project_root, folder) / folder).resolve()


def open_for_push(ref: str, mode: str, project_root: Path, new_folder: str) -> tuple[Storage, str]:
    """The folder to publish into. A `new` location gets a fresh folder, `new_folder`, inside it."""
    folder = _folder(ref, project_root)
    if mode == "new":
        folder = folder / new_folder
    return LocalStorage(folder), str(folder)


def reserve_folder(ref: str, project_root: Path, report_id: str, stamp: str) -> tuple[Storage, str]:
    """The folder the next snapshot will be published into: `<report id>-<stamp>`, made empty. Its address is known
    already, so it needs no placeholder file, and an empty folder is not a snapshot."""
    name = f"{report_id}-{stamp}"
    path = _folder(ref, project_root) / name
    if path.exists() and any(path.iterdir()):
        raise LocationError(f"{path} already holds files, so it cannot be reserved for the next snapshot")
    return LocalStorage(path), name


def open_reserved(ref: str, project_root: Path, folder: str) -> tuple[Storage, str]:
    path = _folder(ref, project_root) / folder
    return LocalStorage(path), str(path)


def finish_reserved(ref: str, project_root: Path, folder: str, name: str) -> str:
    """The folder already has the name its address gave it."""
    return folder


def snapshot_names(ref: str, project_root: Path, report_id: str) -> list[str]:
    """The snapshot folders of a `new` location (`<report id>-<time>`, once published), newest first."""
    folder = _folder(ref, project_root)
    found = sorted(p.name for p in folder.glob(f"{report_id}-*") if (p / "publication.json").is_file()) \
        if folder.is_dir() else []
    return found[::-1]


def open_snapshot(ref: str, project_root: Path, name: str, write: bool = False) -> tuple[Storage, str]:
    """The snapshot folder `name` of a `new` location (one that `snapshot_names` listed)."""
    folder = _folder(ref, project_root) / name
    return LocalStorage(folder), str(folder)


def open_for_pull(ref: str, mode: str, project_root: Path, report_id: str,
                  write: bool = False, record: str = "publication.json") -> tuple[Storage, str]:
    """The folder to read from. A `new` location means its newest snapshot. `write` is unused: only Drive
    needs a different sign-in to change what it opened."""
    if mode == "new":
        names = snapshot_names(ref, project_root, report_id)
        if not names:
            raise NothingPublished(f"No publications of {report_id} under {_folder(ref, project_root)}")
        return open_snapshot(ref, project_root, names[0])
    folder = _folder(ref, project_root)
    if not (folder / record).is_file():
        raise NothingPublished(f"Nothing has been published at {folder}")
    return LocalStorage(folder), str(folder)
