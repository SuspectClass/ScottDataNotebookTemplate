"""Publish a report's input data to a storage location, and fetch it back.

A data publication is the files the report's `inputs` patterns match under its data folder, at
their paths relative to it (the names the run manifest's `inputs` use), plus a
`data-publication.json` written last that records each file's id, version and sha256. Someone
who pulls it into their own data folder can then check it against a run's manifest.

A file whose run recorded it as a `link` (see `input_sources`) is not uploaded: its record holds its `url`, `sha256` and
`size`, and pulling the data downloads it from there, checked against that hash.

Data that sits under a folder marked `.unredacted` is never published.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from civic_notebook_tools.provenance.run_manifest import file_digest
from civic_notebook_tools.provenance.unredacted import MARKER, unredacted_inputs

from ..link_download import Opener, download
from .base import Storage, normalize_path, sha256_hex
from .publication import PublishError, holds, write_files

DATA_PUBLICATION = "data-publication.json"
SCHEMA = 1


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class DataFile:
    path: str  # relative to the data folder
    source: Path
    sha256: str
    size: int
    url: str | None = None  # a link: not stored in the location, fetched again from here


def plan_data(data_dir: Path, files: Iterable[Path], links: dict[str, str] | None = None) -> list[DataFile]:
    """The input files to publish; `links` maps the names of those that are links to their URLs. Refuses before
    anything is written if there are none, any is unredacted, or a link is not an https URL."""
    found = sorted(set(files))
    if not found:
        raise PublishError(f"The run read no input files under {data_dir}")
    marked = unredacted_inputs(found, relative_to=data_dir)
    if marked:
        raise PublishError(f"Cannot publish data under a folder marked {MARKER}: " + ", ".join(marked[:10])
                           + (f" (+{len(marked) - 10} more)" if len(marked) > 10 else ""))
    planned = []
    for path in found:
        name = normalize_path(path.relative_to(data_dir).as_posix())
        url = (links or {}).get(name)
        if url is not None and not url.startswith("https://"):
            raise PublishError(f"{name} is a link, so its download link must be an https:// URL")
        planned.append(DataFile(name, path, file_digest(path), path.stat().st_size, url))
    return planned


def files_of_run(manifest: dict[str, Any], data_dir: Path) -> list[Path]:
    """The input files a run's manifest names, found under `data_dir`, each checked against the sha256 the run recorded.

    A notebook records the files it reads as it reads them (`InputFiles`), so the manifest, not a pattern, says which
    files make up the data. Refuses before anything is written if one is missing or is no longer what the run read.
    """
    recorded: dict[str, str] = manifest.get("inputs") or {}
    problems = []
    found = []
    for name, digest in sorted(recorded.items()):
        path = data_dir / normalize_path(name)
        if not path.is_file():
            problems.append(f"missing: {name}")
        elif file_digest(path) != digest:
            problems.append(f"changed since the run read it: {name}")
        else:
            found.append(path)
    if problems:
        raise PublishError(f"The data under {data_dir} is not what the run read ("
                           + "; ".join(problems[:10]) + (f"; +{len(problems) - 10} more" if len(problems) > 10 else "") + ")")
    return found


@dataclass
class DataPublishResult:
    written: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    linked: list[str] = field(default_factory=list)  # recorded as URLs, not stored
    orphaned: list[str] = field(default_factory=list)  # in the location, not in this publication
    publication: dict[str, Any] = field(default_factory=dict)
    changed: bool = False


def _comparable(publication: dict[str, Any]) -> tuple[Any, ...]:
    return tuple((f["path"], f.get("id"), f.get("version"), f["sha256"], f.get("url")) for f in publication["files"])


def read_data_publication(storage: Storage, version: str | None = None) -> dict[str, Any]:
    if storage.stat(DATA_PUBLICATION) is None:
        raise PublishError(f"No data has been published here ({DATA_PUBLICATION} is missing)")
    publication: dict[str, Any] = json.loads(storage.read(DATA_PUBLICATION, version))
    if publication.get("schema") != SCHEMA:
        raise PublishError(f"Unsupported {DATA_PUBLICATION} schema: {publication.get('schema')!r}")
    return publication


def publish_data(files: list[DataFile], storage: Storage, *, report: str, pin: bool = True,
                 now: Callable[[], datetime] = _now) -> DataPublishResult:
    """Publish the files, then the record of them. A file the location already holds is not uploaded again."""
    existing = read_data_publication(storage) if storage.stat(DATA_PUBLICATION) is not None else None
    result = DataPublishResult()
    result.written, result.unchanged, records = write_files(
        storage, [(f.path, f.source.read_bytes, f.sha256) for f in files if f.url is None], pin=pin)
    records += [{"path": f.path, "sha256": f.sha256, "size": f.size, "url": f.url} for f in files if f.url is not None]
    result.linked = sorted(f.path for f in files if f.url is not None)
    publication = {"schema": SCHEMA, "report": report, "published_at": now().isoformat(),
                   "files": sorted(records, key=lambda r: r["path"])}
    if existing is not None and _comparable(existing) == _comparable(publication):
        result.publication = existing
    else:
        storage.write(DATA_PUBLICATION, (json.dumps(publication, indent=2, sort_keys=True) + "\n").encode("utf-8"),
                      pin=pin)
        result.publication, result.changed = publication, True
    listed = {r["path"] for r in records} | {DATA_PUBLICATION}
    result.orphaned = sorted(e.path for e in storage.entries() if e.path not in listed)
    return result


def preview_data(files: list[DataFile], storage: Storage) -> DataPublishResult:
    """What `publish_data` would do, without writing anything."""
    result = DataPublishResult()
    present = {e.path: e for e in storage.entries()}
    for f in files:
        if f.url is not None:
            result.linked.append(f.path)
            continue
        (result.unchanged if holds(present.get(f.path), f.source.read_bytes, f.sha256) else result.written).append(f.path)
    listed = {f.path for f in files} | {DATA_PUBLICATION}
    result.orphaned = sorted(e.path for e in storage.entries() if e.path not in listed)
    return result


@dataclass(frozen=True)
class DataPullResult:
    files: int
    bytes: int


def version_matching(storage: Storage, inputs: dict[str, str]) -> str:
    """The newest version of the data publication that holds every input at the sha256 a run's manifest names."""
    newest_problems: list[str] = []
    for version in reversed(storage.versions(DATA_PUBLICATION)):
        held = {f["path"]: f["sha256"] for f in read_data_publication(storage, version.id)["files"]}
        differ = sorted(name for name, digest in inputs.items() if held.get(name) != digest)
        if not differ:
            return version.id
        newest_problems = newest_problems or differ
    shown = ", ".join(newest_problems[:6]) + (f" (+{len(newest_problems) - 6} more)" if len(newest_problems) > 6 else "")
    raise PublishError(f"No version of the published data matches the inputs of that publication; "
                       f"the newest version differs in: {shown}")


def pull_data(storage: Storage, destination: Path, *, version: str | None = None, opener: Opener | None = None,
              say: Callable[[str], None] | None = None) -> DataPullResult:
    """Fetch the published data (or an earlier `version` of it) into a new or empty folder, every file checked.

    A file recorded as a link (a `url`) is downloaded from there instead of read from the location; `opener` is how
    (the default is a plain https download) and `say` hears each one before it starts.

    The files are collected beside the destination and moved into place only when all of them
    check out, so a failure leaves nothing behind.
    """
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise PublishError(f"Destination must be new or empty: {destination}")
    publication = read_data_publication(storage, version)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # beside the destination, not under TMPDIR: the files are then moved, not copied, into place
    partial = Path(tempfile.mkdtemp(prefix=f".{destination.name}-partial-", dir=destination.parent))
    try:
        total = 0
        for record in publication["files"]:
            path = normalize_path(record["path"])
            if "url" in record:
                if say:
                    say(f"downloading {path} ({record.get('size', 0) / 1_000_000:,.1f} MB) from {record['url']}")
                try:
                    total += download(record["url"], partial / path, record["sha256"], opener=opener)
                except (ValueError, OSError) as error:
                    raise PublishError(f"Cannot pull; nothing was kept: {path}: {error}") from error
                continue
            data = storage.read(path, record["version"] if version is not None else None)  # an earlier publication
            if sha256_hex(data) != record["sha256"]:                                       # names each file's version
                raise PublishError(f"Cannot pull; nothing was kept: {path} differs from the data publication")
            target = partial / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            total += len(data)
        (partial / DATA_PUBLICATION).write_bytes(storage.read(DATA_PUBLICATION, version))
        if destination.exists():
            destination.rmdir()
        os.replace(partial, destination)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    return DataPullResult(len(publication["files"]), total)
