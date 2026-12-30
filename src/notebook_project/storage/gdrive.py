"""Google Drive as a storage host: a folder of files with Drive's revision history.

`GDriveStorage` talks to Drive only through a `GDriveClient` (`gdrive_google.py`), so it is tested
with an in-memory stand-in for the client, and the Google libraries (the optional `storage` Poetry
group) are needed only to connect for real.

In Drive:

* A path is a chain of folder and file names under a root folder. Drive allows two items
  with the same name in one folder; that is an error here, not a guess.
* A file keeps its id when it is updated, and each update is a revision, so `Entry.id` is
  stable and `Entry.version` is the head revision.

A location's url is `gdrive:<folder id>` or the link to a drive.google.com folder (see `parse_url`).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from civic_notebook_tools.storage.base import Entry, NothingPublished, NotFound, Storage, StorageError, Version, normalize_path

if TYPE_CHECKING:
    from .gdrive_google import GDriveClient

FOLDER_CONTENT_TYPE = "application/vnd.google-apps.folder"
GOOGLE_NATIVE_APP_PREFIX = "application/vnd.google-apps."  # Docs, Sheets, Slides: no bytes to download
LOCK_REASON = "Published: a change makes it differ from its publication.json (poe publications rollback undoes one)"
_GDRIVE_URL = re.compile(r"gdrive:(?P<id>[A-Za-z0-9_-]+)|https://drive\.google\.com/.*/folders/(?P<web>[A-Za-z0-9_-]+)")


def _locked(item: dict[str, Any]) -> bool:
    """Whether Drive reports a read-only content restriction on the file."""
    return any(restriction.get("readOnly") for restriction in item.get("contentRestrictions") or [])


def _usable(name: str) -> bool:
    """False for names that cannot be a path segment here (`/` or `\\` inside a Drive name)."""
    if "/" in name:
        return False
    try:
        normalize_path(name)
    except StorageError:
        return False
    return True


def _entry(path: str, item: dict[str, Any]) -> Entry:
    """Drive reports an md5 and a sha256 for an ordinary file, and neither for a native Google document."""
    hashes = {name: item[key] for name, key in (("sha256", "sha256Checksum"), ("md5", "md5Checksum")) if item.get(key)}
    return Entry(path, int(item.get("size") or 0), hashes, item["id"], item.get("headRevisionId", ""))


class GDriveStorage(Storage):
    """The files under one Drive folder."""

    capabilities = frozenset({"versioning", "stable_ids", "write"})
    lock_on_write = True  # a location's `lock = false` sets this to False

    def __init__(self, client: GDriveClient, folder_id: str):
        self.client = client
        self.folder_id = folder_id
        self._folders: dict[str, str] = {}  # folder ids found or made by `write`, by path

    def download_url(self, file_id: str) -> str:
        """Public files download from here without an API key; plain `uc?export=download` fails for large ones."""
        return f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"

    def reference(self, file_id: str) -> str:
        return file_id

    # -- finding things ----------------------------------------------------------

    def _children(self, folder_id: str) -> list[dict[str, Any]]:
        return [item for item in self.client.list_children(folder_id) if _usable(item["name"])]

    def _child_named(self, folder_id: str, name: str, where: str) -> dict[str, Any] | None:
        """The item called `name` in the folder; None if there is none. Drive allows several, which is an error."""
        matches = [child for child in self._children(folder_id) if child["name"] == name]
        if len(matches) > 1:
            raise StorageError(f"Drive has {len(matches)} items named {name!r} in one folder (in {where}); "
                               "rename or remove the extra ones")
        return matches[0] if matches else None

    def _item_at_path(self, path: str) -> dict[str, Any]:
        """The Drive item at `path`; NotFound if there is none, StorageError if the name is ambiguous."""
        folder_id, item = self.folder_id, {"id": self.folder_id, "mimeType": FOLDER_CONTENT_TYPE}
        for name in normalize_path(path).split("/"):
            if item["mimeType"] != FOLDER_CONTENT_TYPE:
                raise NotFound(f"Not found in Drive: {path}")
            child = self._child_named(folder_id, name, path)
            if child is None:
                raise NotFound(f"Not found in Drive: {path}")
            item = child
            folder_id = item["id"]
        return item

    def _walk(self, folder_id: str, prefix: str) -> list[Entry]:
        found = []
        for item in self._children(folder_id):
            path = f"{prefix}{item['name']}"
            if item["mimeType"] == FOLDER_CONTENT_TYPE:
                found.extend(self._walk(item["id"], path + "/"))
            else:
                found.append(_entry(path, item))
        return found

    # -- Storage -----------------------------------------------------------------

    def entries(self, prefix: str = "") -> list[Entry]:
        entries = self._walk(self.folder_id, "")
        if prefix:
            entries = [e for e in entries if e.path == prefix or e.path.startswith(prefix.rstrip("/") + "/")]
        return sorted(entries, key=lambda entry: entry.path)

    def stat(self, path: str) -> Entry | None:
        try:
            item = self._item_at_path(path)
        except NotFound:
            return None
        return None if item["mimeType"] == FOLDER_CONTENT_TYPE else _entry(path, item)

    def read(self, path: str, version: str | None = None) -> bytes:
        """The file's content, or an old revision's. A native Google document has no file content to read."""
        item = self._item_at_path(path)
        if item["mimeType"] == FOLDER_CONTENT_TYPE:
            raise NotFound(f"A folder, not a file: {path}")
        if item["mimeType"].startswith(GOOGLE_NATIVE_APP_PREFIX):
            raise StorageError(f"{path} is a Google document, which has no file content to read")
        if version is None:
            return self.client.download_bytes(item["id"])
        return self.client.download_revision_bytes(item["id"], version)

    def versions(self, path: str) -> list[Version]:
        item = self._item_at_path(path)
        if item["mimeType"] == FOLDER_CONTENT_TYPE:
            raise NotFound(f"A folder, not a file: {path}")
        revisions = sorted(self.client.list_revisions(item["id"]), key=lambda r: r["modifiedTime"])
        return [Version(r["id"], r["modifiedTime"], int(r.get("size") or 0),
                        {"md5": r["md5Checksum"]} if r.get("md5Checksum") else {}, bool(r.get("keepForever")))
                for r in revisions]

    def _find_or_create_folder(self, directory: str) -> str:
        """The id of the folder at `directory` ("" is the root), making any that are missing."""
        if not directory:
            return self.folder_id
        if directory not in self._folders:
            parent, _, name = directory.rpartition("/")
            parent_id = self._find_or_create_folder(parent)
            existing = self._child_named(parent_id, name, directory)
            if existing is not None and existing["mimeType"] != FOLDER_CONTENT_TYPE:
                raise StorageError(f"Cannot write under {directory}: it is a file in Drive, not a folder")
            made = existing if existing is not None else self.client.create_folder(parent_id, name)
            self._folders[directory] = str(made["id"])
        return self._folders[directory]

    def write(self, path: str, data: bytes, *, pin: bool = False) -> Entry:
        """Create the file (and any folders above it), or update it in place: same id, a new revision."""
        path = normalize_path(path)
        directory, _, name = path.rpartition("/")
        if not _usable(name):
            raise StorageError(f"Cannot use {name!r} as a Drive file name")
        try:
            item = self._item_at_path(path)
        except NotFound:
            created = self.client.create_file(self._find_or_create_folder(directory), name, data, keep=pin)
            return _entry(path, self._lock(path, created))
        if item["mimeType"] == FOLDER_CONTENT_TYPE:
            raise StorageError(f"{path} is a folder in Drive, not a file")
        if item["mimeType"].startswith(GOOGLE_NATIVE_APP_PREFIX):
            raise StorageError(f"{path} is a Google document, which cannot be overwritten with file content")
        was_locked = _locked(item)
        if was_locked:
            self.client.set_lock(item["id"], False)
        try:
            updated = self.client.update_file(item["id"], name, data, keep=pin)
        except BaseException:
            if was_locked:
                try:
                    self._lock(path, item)
                except StorageError:
                    pass  # the update's own error is the one to report
            raise
        return _entry(path, self._lock(path, updated))

    def is_locked(self, path: str) -> bool:
        """Whether the file is locked against edits (a read-only content restriction)."""
        return _locked(self._item_at_path(path))

    def set_locked(self, path: str, locked: bool) -> bool:
        """Lock or unlock a file that is already there; False when it already was as asked."""
        item = self._item_at_path(path)
        if item["mimeType"] == FOLDER_CONTENT_TYPE:
            raise StorageError(f"{path} is a folder in Drive, not a file")
        if _locked(item) == locked:
            return False
        self.client.set_lock(item["id"], locked, LOCK_REASON)
        return True

    def _lock(self, path: str, item: dict[str, Any]) -> dict[str, Any]:
        """Lock a published file against accidental edits, unless the location turned locking off."""
        if not self.lock_on_write:
            return item
        try:
            return self.client.set_lock(item["id"], True, LOCK_REASON)
        except StorageError as error:
            raise StorageError(f"{path} was written but could not be locked against edits: {error}. To publish "
                               "here without locking, set `lock = false` for this location in config/reports.toml") from error

    def delete(self, path: str) -> None:
        """Move the file to Drive's trash, where its owner can still recover it."""
        item = self._item_at_path(path)
        if item["mimeType"] == FOLDER_CONTENT_TYPE:
            raise StorageError(f"{path} is a folder; only files can be deleted")
        if _locked(item):
            self.client.set_lock(item["id"], False)
        self.client.trash(item["id"])

    def pin(self, path: str, version: str) -> None:
        """Keep a revision forever; Drive otherwise expires old revisions after about 30 days."""
        item = self._item_at_path(path)
        if item["mimeType"] == FOLDER_CONTENT_TYPE:
            raise NotFound(f"A folder, not a file: {path}")
        if version not in {r["id"] for r in self.client.list_revisions(item["id"])}:
            raise NotFound(f"{path} version {version}")
        self.client.keep_revision(item["id"], version)

    # -- folders (for a location that makes a new folder per publication) --------

    def subfolders(self) -> list[str]:
        """Names of the folders directly inside this one."""
        return sorted(item["name"] for item in self._children(self.folder_id) if item["mimeType"] == FOLDER_CONTENT_TYPE)

    def make_child(self, name: str) -> GDriveStorage:
        """A new folder `name` inside this one, and the storage rooted at it."""
        if not _usable(name) or self._child_named(self.folder_id, name, name) is not None:
            raise StorageError(f"Cannot make a new Drive folder named {name!r} (invalid, or already there)")
        return GDriveStorage(self.client, str(self.client.create_folder(self.folder_id, name)["id"]))

    def rename_folder(self, name: str) -> None:
        """Give this folder (a child of its parent) a new name."""
        if not _usable(name):
            raise StorageError(f"Cannot name a Drive folder {name!r}")
        self.client.rename(self.folder_id, name)

    def child(self, name: str) -> GDriveStorage:
        """The storage rooted at the folder `name` inside this one."""
        item = self._item_at_path(name)
        if item["mimeType"] != FOLDER_CONTENT_TYPE:
            raise NotFound(f"Not a folder: {name}")
        return GDriveStorage(self.client, item["id"])


# -- locations ------------------------------------------------------------------


def parse_url(url: str) -> str | None:
    """The folder id in `gdrive:<id>` or a drive.google.com folder link; None if `url` is neither."""
    match = _GDRIVE_URL.match(url)
    return (match.group("id") or match.group("web")) if match else None


def connect_client(write: bool = False) -> GDriveClient:
    """A Drive client for the saved sign-in (replaced in tests). Publishing needs `write`."""
    from .gdrive_google import connect

    return connect(write=write)


def open_for_push(folder_id: str, mode: str, project_root: Path, new_folder: str) -> tuple[Storage, str]:
    """The Drive folder to publish into. A `new` location gets a fresh folder, `new_folder`, inside it."""
    root = GDriveStorage(connect_client(write=True), folder_id)
    label = f"Google Drive folder {folder_id}"
    if mode == "new":
        return root.make_child(new_folder), f"{label}/{new_folder}"
    return root, label


def reserve_folder(folder_id: str, project_root: Path, report_id: str, stamp: str) -> tuple[Storage, str]:
    """A new empty folder `reserved-<stamp>` in the snapshots folder, for a snapshot to be published into later. It is
    not named for the report, so it is not a snapshot until the push renames it."""
    child = GDriveStorage(connect_client(write=True), folder_id).make_child(f"reserved-{stamp}")
    return child, child.folder_id


def open_reserved(folder_id: str, project_root: Path, folder: str) -> tuple[Storage, str]:
    """The folder `reserve_folder` made (`folder` is what it returned)."""
    return GDriveStorage(connect_client(write=True), folder), f"Google Drive folder {folder_id}/{folder}"


def finish_reserved(folder_id: str, project_root: Path, folder: str, name: str) -> str:
    """Name the reserved folder for its snapshot, now that it holds one. Returns the name."""
    GDriveStorage(connect_client(write=True), folder).rename_folder(name)
    return name


def snapshot_names(folder_id: str, project_root: Path, report_id: str) -> list[str]:
    """The snapshot folders of a `new` location (`<report id>-<time>`, once published), newest first."""
    root = GDriveStorage(connect_client(), folder_id)
    named = sorted((n for n in root.subfolders() if n.startswith(f"{report_id}-")), reverse=True)
    return [name for name in named if root.child(name).stat("publication.json") is not None]


def open_snapshot(folder_id: str, project_root: Path, name: str, write: bool = False) -> tuple[Storage, str]:
    """The snapshot folder `name` of a `new` location (one that `snapshot_names` listed)."""
    root = GDriveStorage(connect_client(write=write), folder_id)
    return root.child(name), f"Google Drive folder {folder_id}/{name}"


def open_for_pull(folder_id: str, mode: str, project_root: Path, report_id: str,
                  write: bool = False, record: str = "publication.json") -> tuple[Storage, str]:
    """The Drive folder to read from. A `new` location means its newest snapshot.

    `write` is for a rollback, which changes what it opened: it then needs a write sign-in.
    """
    root = GDriveStorage(connect_client(write=write), folder_id)
    label = f"Google Drive folder {folder_id}"
    if mode == "new":
        for name in sorted((n for n in root.subfolders() if n.startswith(f"{report_id}-")), reverse=True):
            storage = root.child(name)
            if storage.stat("publication.json") is not None:
                return storage, f"{label}/{name}"
        raise NothingPublished(f"No publications of {report_id} in {label}")
    if root.stat(record) is None:
        raise NothingPublished(f"Nothing has been published at {label}")
    return root, label
