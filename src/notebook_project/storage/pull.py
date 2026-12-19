"""Copy a publication from a storage location into a local directory, verified.

The result mirrors the location: the sealed export folder as it was published
(``manifest.json`` and every artifact at its own path), plus ``publication.json`` saying
which versions it came from.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .base import Storage, normalize_path, sha256_hex
from .publication import MANIFEST, PUBLICATION, PublishError, read_publication


@dataclass(frozen=True)
class PullResult:
    files: int
    bytes: int
    publication: dict[str, Any]


def pull(storage: Storage, destination: Path, *, version: str | None = None) -> PullResult:
    """Download the head publication (or `version` of publication.json) into `destination`.

    Every file is read and checked against the publication's sha256 before anything is
    written, so a failure leaves `destination` untouched. `destination` must not exist
    or must be an empty directory.
    """
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise PublishError(f"Destination must be new or empty: {destination}")
    publication = read_publication(storage, version)
    raw_publication = storage.read(PUBLICATION, version)

    contents: dict[str, bytes] = {}
    problems = []
    for record in publication["files"]:
        path = normalize_path(record["path"])
        # An older publication names the version of each file it was made from.
        data = storage.read(path, record["version"] if version is not None else None)
        if sha256_hex(data) != record["sha256"]:
            problems.append(f"content differs from the publication: {path}")
        contents[path] = data
    if MANIFEST not in contents:
        problems.append(f"the publication does not list {MANIFEST}")
    elif sha256_hex(contents[MANIFEST]) != publication["manifest_sha256"]:
        problems.append(f"{MANIFEST} does not match the publication's manifest_sha256")
    if problems:
        raise PublishError("Cannot pull; nothing was written: " + "; ".join(problems[:10]))

    for path, data in contents.items():
        target = destination / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (destination / PUBLICATION).write_bytes(raw_publication)
    return PullResult(len(contents), sum(len(data) for data in contents.values()), publication)
