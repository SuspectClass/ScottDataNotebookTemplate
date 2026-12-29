"""Publish a sealed export folder to a storage location, and manage its history.

The folder is the one `civic_notebook_tools.provenance.seal` writes a run manifest into (the report's exports).
A location mirrors it, so a file's path in the location is its path in the folder:

    publication.json                       small; about THIS publication only
    manifest.json                          the folder's run manifest, published verbatim
    <artifact path>                        every file the manifest lists under `artifacts`

`publication.json` is written last. It records, for every published file (including
manifest.json), the storage id, version, size and sha256, plus the sha256 of
manifest.json it describes. Because it is last, an interrupted publish leaves the old
publication pointing at older versions, which `verify` reports as drift.

Only files the manifest lists are published. The manifest is published as it stands, so
`check_manifest_publishable` refuses one that is not `complete`, has absolute paths, was
made from a dirty Git tree, or read inputs from a directory marked `.unredacted`.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from civic_notebook_tools.project.ignore_patterns import matches_ignore_patterns
from civic_notebook_tools.provenance.run_manifest import COMPLETE
from civic_notebook_tools.provenance.seal import FolderDifferences, absolute_paths, compare_folder
from civic_notebook_tools.provenance.unredacted import MARKER
from .base import Entry, Storage, StorageError, Version, normalize_path, sha256_hex

MANIFEST = "manifest.json"
PUBLICATION = "publication.json"
BOOTSTRAP = "bootstrap.sh"  # older pushes wrote this beside a publication; it was the tool's, not part of what is published
SCHEMA = 1
RESERVED_BYTES = (json.dumps({"schema": 1, "reserved": True}) + "\n").encode("utf-8")  # see `reserve`
GENERATOR = "notebook_project.storage/1"


class PublishError(StorageError):
    """The folder cannot be published, or the location cannot be changed safely."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _dump(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


# -- the capture --------------------------------------------------------------


def check_manifest_publishable(manifest: dict[str, Any], *, allow_dirty: bool = False) -> None:
    """Refuse a run manifest that must not be published as-is."""
    problems = []
    if manifest.get("kind") != "run":
        problems.append(f"this is not a run manifest (kind={manifest.get('kind')!r})")
    elif manifest.get("status") != COMPLETE:
        reason = manifest.get("mixed_reason") or (manifest.get("failure") or {}).get("message") or ""
        problems.append(f"the folder's status is {manifest.get('status')!r}, not {COMPLETE!r}"
                        + (f" ({reason})" if reason else "") + "; run the report again")
    unredacted = manifest.get("unredacted_inputs")
    if unredacted is None:
        problems.append("the manifest predates the unredacted-input check (no unredacted_inputs); seal again")
    elif unredacted:
        problems.append(f"{len(unredacted)} input file(s) are under a directory marked {MARKER}, "
                        f"e.g. {', '.join(unredacted[:5])}")
    git = manifest.get("git") or {}
    if not allow_dirty and git.get("clean") is not True:
        problems.append("the run was not made from a clean Git tree "
                        f"(git.clean={git.get('clean')!r}); its commit does not describe the code that ran")
    if manifest.get("environment_matches_lock") is False:
        problems.append("the environment that ran did not match poetry.lock")
    if leaked := absolute_paths(manifest):  # sealing refuses these too; a manifest edited since would get here
        problems.append("the manifest contains local paths and cannot be published verbatim: "
                        + ", ".join(leaked[:5]))
    if problems:
        raise PublishError("; ".join(problems))


@dataclass(frozen=True)
class PlannedFile:
    path: str  # location path
    source: Path
    sha256: str


@dataclass(frozen=True)
class Plan:
    manifest_bytes: bytes
    manifest: dict[str, Any]
    files: tuple[PlannedFile, ...]  # the manifest's artifacts, sorted by path
    strays: tuple[str, ...]  # files in the folder the manifest does not list


def plan_folder(folder: Path, *, allow_dirty: bool = False, strict: bool = False) -> Plan:
    """Decide exactly what would be published; raise before anything is written.

    The manifest is trusted only as far as the folder agrees with it right now: the folder is read
    again and compared with the manifest's `artifacts` (`civic_notebook_tools.provenance.seal.compare_folder`).
    """
    folder = folder.resolve()
    manifest_file = folder / MANIFEST
    if not manifest_file.is_file():
        raise PublishError(f"Not a sealed export folder (no {MANIFEST}; run the report with `poe execute`): {folder}")
    manifest_bytes = manifest_file.read_bytes()
    manifest = json.loads(manifest_bytes)
    check_manifest_publishable(manifest, allow_dirty=allow_dirty)

    listed = {name: digest for name, digest in (manifest.get("artifacts") or {}).items()
              if not matches_ignore_patterns(name)}  # not published, even if an earlier seal listed it
    paths = {name: normalize_path(name) for name in listed}  # a listed path must stay inside the folder
    found = compare_folder(folder, manifest)
    problems = FolderDifferences(found.missing, [], found.changed).problems()
    problems += [f"is a symlink: {name}" for name in sorted(listed) if (folder / paths[name]).is_symlink()]
    if problems:
        raise PublishError("Cannot publish; " + "; ".join(problems[:10])
                           + (f" (+{len(problems) - 10} more)" if len(problems) > 10 else ""))
    if found.unlisted and strict:
        raise PublishError("Files in the folder are not in the manifest: " + ", ".join(found.unlisted[:10]))
    if not listed:
        raise PublishError("The manifest lists no artifacts to publish")
    files = tuple(PlannedFile(paths[name], folder / paths[name], listed[name]) for name in sorted(listed))
    return Plan(manifest_bytes, manifest, files, tuple(found.unlisted))


# -- publish ------------------------------------------------------------------


@dataclass
class PublishResult:
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    strays: list[str] = field(default_factory=list)  # on disk, not in the manifest; not published
    orphaned: list[str] = field(default_factory=list)  # in the location, not in this publication
    copied: list[str] = field(default_factory=list)  # extra names a published file was also written under
    publication: dict[str, Any] | None = None
    changed: bool = False


def _record(path: str, entry: Entry, sha256: str) -> dict[str, Any]:
    return {"path": path, "id": entry.id, "version": entry.version, "sha256": sha256, "size": entry.size}


def _comparable(publication: dict[str, Any]) -> tuple[Any, ...]:
    return (publication.get("manifest_sha256"), publication.get("git_remote"), publication.get("data"),
            tuple((f["path"], f["id"], f["version"], f["sha256"]) for f in publication["files"]))


def holds(entry: Entry | None, read: Callable[[], bytes], digest: str) -> Entry | None:
    """`entry` (what the location has at a path) if it already has this content, else None. Reads the file only if
    the location cannot report a sha256."""
    if entry is not None and (entry.hashes.get("sha256") == digest
                              or ("sha256" not in entry.hashes and entry.matches(read()))):
        return entry
    return None


def write_files(storage: Storage, sources: Iterable[tuple[str, Callable[[], bytes], str]], *,
                pin: bool) -> tuple[list[str], list[str], list[dict[str, Any]]]:
    """Write each file the location does not already hold; return what was written, what was unchanged, and a record of each.

    A source is a path, a function that reads the file's bytes, and the file's sha256. A file the
    location already reports that sha256 for is not read or written, so it gets no new version.
    """
    written: list[str] = []
    unchanged: list[str] = []
    records: list[dict[str, Any]] = []
    present = {e.path: e for e in storage.entries()}  # one listing, not one lookup per file
    for path, read, digest in sources:
        entry = holds(present.get(path), read, digest)
        if entry is not None:
            unchanged.append(path)  # identical content: do not create a version
        else:
            entry = storage.write(path, read(), pin=pin)
            written.append(path)
        records.append(_record(path, entry, digest))
    return written, unchanged, records


def publish(folder: Path, storage: Storage, *, git_remote: str | None = None, data: dict[str, str] | None = None,
            pin: bool = True, allow_dirty: bool = False, strict: bool = False, allow_unversioned: bool = False,
            now: Callable[[], datetime] = _now, replaces: str | None = None,
            copies: Iterable[tuple[str, str]] = (), ignore: Collection[str] = ()) -> PublishResult:
    """Publish a sealed folder's artifacts and manifest; update a location in place if it has one.

    `copies` are (extra name, published file) pairs: the file is also written under the extra name, so a link made to a
    file by that name keeps showing the current version. A copy is not part of the publication: it is not in
    `publication.json`, is not verified or rolled back, and a pulled run does not contain it. `ignore` names files that
    live in the folder but are not ours, so they are not reported as left over (the copies' names never are).

    `data` says where the input data is published (`{"url": ..., "record_id": ...}`: the data location and the id of
    its data-publication.json), so someone with only this publication can find it. `replaces` is the earlier id of a
    renamed report, whose publication this one may take the place of."""
    plan = plan_folder(folder, allow_dirty=allow_dirty, strict=strict)
    copies = tuple(copies)
    by_path = {f.path: f for f in plan.files}
    for extra, source in copies:
        if source not in by_path:
            raise PublishError(f"Cannot copy {source!r} as {extra!r}: the run did not publish a file named {source!r}")
        if extra in by_path or extra in (MANIFEST, PUBLICATION, BOOTSTRAP):
            raise PublishError(f"Cannot copy {source!r} as {extra!r}: the publication already has a file by that name")
    existing = _head_publication(storage)
    if existing is not None and "versioning" not in storage.capabilities and not allow_unversioned:
        raise PublishError("This location keeps no version history, so an in-place update could not be "
                           "rolled back. Pass allow_unversioned to update it anyway.")

    if existing is not None and storage.stat(MANIFEST) is not None:
        held = json.loads(storage.read(MANIFEST)).get("report_id")
        made_by = json.loads(plan.manifest_bytes).get("report_id")
        if held and made_by and held not in (made_by, replaces):  # one report must not take another's place
            raise PublishError(f"This location holds a publication of the report {held!r}, not {made_by!r}; "
                               f"publish each report to its own location (if the report {held!r} was renamed, "
                               f"push with --replaces {held})")

    result = PublishResult(strays=list(plan.strays))
    result.written, result.unchanged, records = write_files(storage, [
        (MANIFEST, lambda: plan.manifest_bytes, sha256_hex(plan.manifest_bytes)),
        *((f.path, f.source.read_bytes, f.sha256) for f in plan.files),
    ], pin=pin)

    if copies:  # after the published files, and kept out of the publication's record
        write_files(storage, [(extra, by_path[source].source.read_bytes, by_path[source].sha256)
                              for extra, source in copies], pin=pin)
        result.copied = [extra for extra, _ in copies]
    publication: dict[str, Any] = {
        "schema": SCHEMA, "generator": GENERATOR, "git_remote": git_remote,
        "manifest_sha256": sha256_hex(plan.manifest_bytes),
        "published_at": now().isoformat(),
        "files": sorted(records, key=lambda r: r["path"]),
    }
    if data is not None:
        publication["data"] = data
    if existing is not None and _comparable(existing) == _comparable(publication):
        result.publication = existing
    else:
        storage.write(PUBLICATION, _dump(publication), pin=pin)
        result.publication, result.changed = publication, True
    published = {r["path"] for r in records} | {PUBLICATION, BOOTSTRAP} | {extra for extra, _ in copies} | set(ignore)
    result.orphaned = sorted(e.path for e in storage.entries() if e.path not in published)
    return result


# -- reading, history, rollback, verify -----------------------------------------


def reserve(storage: Storage) -> Entry | None:
    """Make sure `storage` has a `publication.json`, so the address of the publication exists before anything is
    published (a guide can name it). An empty placeholder is written if there is none, and the first push fills
    it in under the same id. None where addresses are known without this (a local folder: an id is a path)."""
    if not storage.assigns_ids_on_create:
        return None
    return storage.stat(PUBLICATION) or storage.write(PUBLICATION, RESERVED_BYTES)


def is_reserved(raw: bytes) -> bool:
    try:
        parsed = json.loads(raw)
    except ValueError:
        return False
    return isinstance(parsed, dict) and parsed.get("reserved") is True


def _head_publication(storage: Storage) -> dict[str, Any] | None:
    if storage.stat(PUBLICATION) is None or is_reserved(storage.read(PUBLICATION)):
        return None  # nothing, or only a reserved place for it
    return read_publication(storage)


def read_publication(storage: Storage, version: str | None = None) -> dict[str, Any]:
    raw = storage.read(PUBLICATION, version)
    if is_reserved(raw):
        raise PublishError("Nothing has been published here yet: this place was reserved for a publication "
                           "(`poe publications push` fills it in)")
    publication: dict[str, Any] = json.loads(raw)
    if publication.get("schema") != SCHEMA:
        raise PublishError(f"Unsupported {PUBLICATION} schema: {publication.get('schema')!r}")
    return publication


def published_versions(storage: Storage, record: str = PUBLICATION) -> list[Version]:
    """The versions of `record` that are publications. On Google Drive a reserved place (`reserve`) is the file's
    first revision, and it is not one."""
    return [version for version in storage.versions(record) if not is_reserved(storage.read(record, version.id))]


def history(storage: Storage) -> list[dict[str, Any]]:
    """Publications, newest first: version, created, published_at, manifest_sha256, files."""
    rows = []
    for version in reversed(published_versions(storage)):
        publication = read_publication(storage, version.id)
        rows.append({"version": version.id, "created": version.created, "pinned": version.pinned,
                     "published_at": publication["published_at"],
                     "manifest_sha256": publication["manifest_sha256"],
                     "files": len(publication["files"]),
                     "restored_from": publication.get("restored_from")})
    return rows


def resolve_version(storage: Storage, text: str, *, record: str = PUBLICATION) -> str:
    """The version of `record` (publication.json unless told otherwise) that `text` names: its id, or the start
    of the date and time it was published."""
    versions = [version.id for version in published_versions(storage, record)]
    if text in versions:
        return text
    published = [(version, json.loads(storage.read(record, version))["published_at"]) for version in versions]
    matches = [(version, when) for version, when in published if when.startswith(text)]
    if not matches:
        raise PublishError(f"No publication has the version or date {text!r} (see `poe publications list`)")
    if len(matches) > 1:
        raise PublishError(f"{text!r} matches {len(matches)} publications; give more of the date: "
                           + ", ".join(when for _, when in matches))
    return matches[0][0]


@dataclass
class RollbackResult:
    restored: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    orphaned: list[str] = field(default_factory=list)
    publication: dict[str, Any] = field(default_factory=dict)


def rollback(storage: Storage, version: str, *, pin: bool = True,
             now: Callable[[], datetime] = _now, leave_alone: Collection[str] = ()) -> RollbackResult:
    """Make the location match an earlier publication, using the version history.

    Every file whose current content differs from that publication is restored first;
    the rollback is rejected before any change if a needed version is gone. A new
    publication.json then records the result (and where it came from), so a rollback
    is itself a version that can be undone by rolling back again.
    """
    target = read_publication(storage, version)
    plan: list[dict[str, Any]] = []
    problems = []
    for record in target["files"]:
        entry = storage.stat(record["path"])
        if entry is not None and _head_sha256(storage, entry) == record["sha256"]:
            continue  # already has the target content
        available = {v.id: v for v in storage.versions(record["path"])} if entry is not None else {}
        if record["version"] not in available:
            problems.append(f"{record['path']} version {record['version']} is no longer available")
        elif _version_sha256(storage, record["path"], available[record["version"]]) != record["sha256"]:
            problems.append(f"{record['path']} version {record['version']} no longer has the published content")
        else:
            plan.append(record)
    if problems:
        raise PublishError("Cannot roll back; nothing was changed: " + "; ".join(problems))

    result = RollbackResult()
    restored_entries: dict[str, Entry] = {}
    for record in plan:
        restored_entries[record["path"]] = storage.restore(record["path"], record["version"], pin=pin)
        result.restored.append(record["path"])
    files = []
    for record in target["files"]:
        entry = restored_entries.get(record["path"]) or storage.stat(record["path"])
        if entry is None:
            raise PublishError(f"{record['path']} is missing after rollback")
        if record["path"] not in restored_entries:
            result.unchanged.append(record["path"])
        files.append({**record, "id": entry.id, "version": entry.version, "size": entry.size})
    publication = {**target, "files": files, "published_at": now().isoformat(),
                   "restored_from": {"version": version, "published_at": target["published_at"]}}
    storage.write(PUBLICATION, _dump(publication), pin=pin)
    result.publication = publication
    keep = {f["path"] for f in files} | {PUBLICATION, BOOTSTRAP} | set(leave_alone)
    result.orphaned = sorted(e.path for e in storage.entries() if e.path not in keep)
    return result


def _version_sha256(storage: Storage, path: str, version: Version) -> str:
    """A version's sha256: as reported by the backend, else computed from its content (Drive revisions report md5)."""
    return version.hashes.get("sha256") or sha256_hex(storage.read(path, version.id))


def _head_sha256(storage: Storage, entry: Entry) -> str:
    """The head's sha256: as reported by the backend, else computed from its content."""
    return entry.hashes.get("sha256") or sha256_hex(storage.read(entry.path))


def verify(storage: Storage) -> list[str]:
    """Problems found comparing the location with its head publication.json (empty = ok)."""
    publication = _head_publication(storage)
    if publication is None:
        return [f"{PUBLICATION} is missing"]
    problems = []
    for record in publication["files"]:
        entry = storage.stat(record["path"])
        if entry is None:
            problems.append(f"missing: {record['path']}")
        elif entry.id != record["id"]:
            problems.append(f"different object: {record['path']}")
        elif entry.version != record["version"]:
            problems.append(f"drift: {record['path']} is at {entry.version}, publication says {record['version']}")
        elif _head_sha256(storage, entry) != record["sha256"]:
            problems.append(f"content differs: {record['path']}")
    manifest_entry = storage.stat(MANIFEST)
    if manifest_entry is not None and sha256_hex(storage.read(MANIFEST)) != publication["manifest_sha256"]:
        problems.append(f"{MANIFEST} does not match the publication's manifest_sha256")
    return problems


def unlisted_files(storage: Storage, leave_alone: Collection[str] = ()) -> list[str]:
    """Files in the location that its head publication does not list (it still holds them, but they are not published),
    other than the names in `leave_alone` (a location's ignored files and copies)."""
    publication = _head_publication(storage)
    if publication is None:
        return []
    listed = {record["path"] for record in publication["files"]} | {PUBLICATION, BOOTSTRAP} | set(leave_alone)
    return sorted(entry.path for entry in storage.entries() if entry.path not in listed)
