"""Named publication locations, read from config/reports.toml.

    [storage]
    default = "official"            # used when --to / --from is not given

    [locations.official]
    url = "../published/official"   # a folder, or gdrive:<folder id> (a Google Drive folder)
    mode = "update"                 # publish in place, keeping version history

    [locations.releases]
    url = "../published/releases"
    mode = "new"                    # every push creates <report id>-<UTC time>/ under url

    [locations.official]
    data = "source-data"            # the location of the input data these runs were made from (see `poe data`)
    report = "synthetic-voting"     # the one report published here; commands then need only the location
    ignore = ["flyer.pdf"]          # files that live in the folder but are not part of the publication; not reported
    copies = { "old-name.docx" = "report.docx" }   # publish report.docx also under old-name.docx, so a link to it stays current
    lock = false                    # Google Drive: do not lock published files against edits (default: lock)

`config/reports.local.toml` (not tracked) overrides or adds locations key by key, so
folder ids and personal paths stay out of the repository. A worktree without its own copy uses the
main checkout's. A relative folder is measured
from the project root, like the report's `../data`.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..config import shared_root
from ..run_manifest import MANIFEST_FILE as MANIFEST
from . import gdrive, local
from .base import LocationError, Storage

BACKENDS = (gdrive, local)  # the first whose parse_url recognises a url opens it; local folders take plain paths

MODES = ("new", "update")
LOCAL_OVERRIDES = "reports.local.toml"


def local_overrides(config: Path) -> Path:
    """The untracked overrides beside `config`: a worktree's own, else the main checkout's.

    `config` is `<project root>/config/reports.toml`; an untracked file is not copied into a new worktree.
    """
    path = config.with_name(LOCAL_OVERRIDES)
    if path.exists():
        return path
    root = config.resolve().parent.parent
    other = shared_root(root) / path.resolve().relative_to(root)
    return other if other.exists() else path


@dataclass(frozen=True)
class Location:
    url: str
    mode: str = "update"
    name: str | None = None  # None: given directly on the command line
    data: str | None = None  # the name of the location that holds the input data of what is published here
    report: str | None = None  # the one report published here
    lock: bool = True  # lock published files against edits where the place can (Google Drive); false turns it off

    ignore: tuple[str, ...] = ()  # files in the folder that are not ours: never reported as left over
    copies: tuple[tuple[str, str], ...] = ()  # (extra name, published file it copies), in name order

    @property
    def copy_names(self) -> tuple[str, ...]:
        return tuple(extra for extra, _ in self.copies)

    @property
    def leave_alone(self) -> frozenset[str]:
        """Names in the folder that are not published files: the ignored ones and the copies' extra names."""
        return frozenset(self.ignore) | set(self.copy_names)


def _read(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    with path.open("rb") as stream:
        return tomllib.load(stream)


def _names(location: str, table: dict[str, Any], key: str) -> tuple[str, ...]:
    value = table.get(key, [])
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise LocationError(f"Location {location!r}: {key} must be a list of file names")
    return tuple(value)


def _copies(location: str, table: dict[str, Any]) -> tuple[tuple[str, str], ...]:
    value = table.get("copies", {})
    if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) and k and v
                                              for k, v in value.items()):
        raise LocationError(f"Location {location!r}: copies must map an extra file name to the published file it copies")
    for extra, source in value.items():
        if "/" in extra or extra == source:
            raise LocationError(f"Location {location!r}: copies names {extra!r}, which must be a plain file name that "
                                "differs from the file it copies")
    return tuple(sorted(value.items()))


def load_locations(config: Path) -> tuple[dict[str, Location], str | None]:
    """The named locations (local overrides applied) and the default location's name."""
    base, local = _read(config), _read(local_overrides(config))
    merged: dict[str, dict[str, Any]] = {}
    for source in (base, local):
        for name, table in (source.get("locations") or {}).items():
            merged[name] = {**merged.get(name, {}), **table}
    locations = {}
    for name, table in merged.items():
        mode = table.get("mode", "update")
        if "url" not in table or mode not in MODES:
            raise LocationError(f"Location {name!r} needs a url and a mode of {' or '.join(MODES)}")
        if not isinstance(table.get("lock", True), bool):
            raise LocationError(f"Location {name!r}: lock must be true or false")
        locations[name] = Location(table["url"], mode, name, table.get("data"), table.get("report"), table.get("lock", True),
                                   ignore=_names(name, table, "ignore"), copies=_copies(name, table))
    for location in locations.values():
        if location.data is not None and location.data not in locations:
            raise LocationError(f"Location {location.name!r} names {location.data!r} as its data, "
                                "which is not defined under [locations]")
    default = (local.get("storage") or {}).get("default") or (base.get("storage") or {}).get("default")
    if default is not None and default not in locations:
        raise LocationError(f"The default location {default!r} is not defined under [locations]")
    return locations, default


def storage_setting(config: Path, key: str) -> str | None:
    """A `[storage]` setting, with `reports.local.toml` overriding the tracked config."""
    local, base = _read(local_overrides(config)), _read(config)
    value = (local.get("storage") or {}).get(key) or (base.get("storage") or {}).get(key)
    return None if value is None else str(value)


def resolve(choice: str | None, locations: dict[str, Location], default: str | None) -> Location:
    """A named location, the default one, or a folder given directly (published in place).

    A bare word that names no location is an error, not a folder: a misspelled name would otherwise
    publish into a new folder of that name. Give a folder as a path (`./name`, `../name`, `/name`).
    """
    if choice is None:
        if default is None:
            raise LocationError("No location given and no [storage] default is configured")
        return locations[default]
    if choice in locations:
        return locations[choice]
    if not any(mark in choice for mark in "/:") and not choice.startswith((".", "~")):
        defined = ", ".join(sorted(locations)) or "none"
        raise LocationError(f"Unknown location {choice!r} (defined: {defined}); to use a folder, give a path such as ./{choice}")
    return Location(choice, "update")


def data_location(choice: str | None, locations: dict[str, Location], data_default: str | None) -> Location:
    """The location of the input data: `choice`, else `[storage] data_default`. It is updated in place."""
    if choice is None and data_default is None:
        raise LocationError("No location given and no [storage] data_default is configured")
    location = resolve(choice or data_default, locations, None)
    if location.mode == "new":
        raise LocationError(f"{location.name or location.url} makes a new folder per push; "
                            "data is kept in one folder that is updated in place")
    return location


def new_name(report_id: str, now: datetime | None = None) -> str:
    return f"{report_id}-{stamp(now)}"


def _backend(url: str) -> tuple[Any, str]:
    """The storage host that owns `url`, and what it calls the place (a folder path or id)."""
    for backend in BACKENDS:
        if (ref := backend.parse_url(url)) is not None:
            return backend, ref
    raise LocationError(f"Storage host {url.split(':', 1)[0]!r} is not available yet; "
                        "only local folders and Google Drive folders are supported")


def open_for_push(location: Location, project_root: Path, report_id: str,
                  now: datetime | None = None) -> tuple[Storage, str]:
    """The storage to publish into, and a label for it. A `new` location gets a fresh folder."""
    backend, ref = _backend(location.url)
    storage, label = backend.open_for_push(ref, location.mode, project_root, new_name(report_id, now))
    return _configured(storage, location), label


def _configured(storage: Storage, location: Location) -> Storage:
    """Apply the location's settings to the storage it opened."""
    if not location.lock and hasattr(storage, "lock_on_write"):
        storage.lock_on_write = False
    return storage


def stamp(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).strftime("%Y%m%dT%H%M%SZ")


def reserve_snapshot(location: Location, project_root: Path, report_id: str,
                     now: datetime | None = None) -> tuple[Storage, str]:
    """A new folder for the location's next snapshot (see `reservations.py`): its storage, and the token
    `open_reserved` and `finish_reserved` take."""
    _require_snapshots(location)
    backend, ref = _backend(location.url)
    storage, folder = backend.reserve_folder(ref, project_root, report_id, stamp(now))
    return storage, folder


def open_reserved(location: Location, project_root: Path, folder: str) -> tuple[Storage, str]:
    """The folder `reserve_snapshot` made, and a label for it."""
    backend, ref = _backend(location.url)
    storage, label = backend.open_reserved(ref, project_root, folder)
    return _configured(storage, location), label


def finish_reserved(location: Location, project_root: Path, folder: str, report_id: str,
                    now: datetime | None = None) -> str:
    """Name the reserved folder for the snapshot published into it. Returns its name."""
    backend, ref = _backend(location.url)
    name: str = backend.finish_reserved(ref, project_root, folder, new_name(report_id, now))
    return name


def _require_snapshots(location: Location) -> None:
    if location.mode != "new":
        raise LocationError(f"{location.name or location.url} keeps one publication, updated in place, "
                            "not snapshots (its mode is update)")


def snapshot_names(location: Location, project_root: Path, report_id: str) -> list[str]:
    """The snapshots of a `new` location, newest first."""
    _require_snapshots(location)
    backend, ref = _backend(location.url)
    names: list[str] = backend.snapshot_names(ref, project_root, report_id)
    return names


def open_for_pull(location: Location, project_root: Path, report_id: str, *, write: bool = False,
                  snapshot: str | None = None, record: str = "publication.json") -> tuple[Storage, str]:
    """The storage to read from. A `new` location means its newest snapshot, or `snapshot` by name.

    `write` is for a rollback, which changes what it opened: a Drive location then needs a write sign-in.
    `record` is the file whose presence means something was published there (the data publication has its own).
    """
    backend, ref = _backend(location.url)
    if snapshot is None:
        storage, label = backend.open_for_pull(ref, location.mode, project_root, report_id, write, record)
    else:
        if snapshot not in snapshot_names(location, project_root, report_id):
            raise LocationError(f"No snapshot {snapshot!r} at {location.name or location.url} "
                                "(see `poe publications snapshots`)")
        storage, label = backend.open_snapshot(ref, project_root, snapshot, write)
    return _configured(storage, location), label


def held_report(location: Location, project_root: Path, report_id: str) -> str | None:
    """The report whose publication a location holds now, or None if it holds none (or is a `new` location, which
    keeps each report's publications in folders of their own)."""
    if location.mode == "new":
        return None
    try:
        storage, _ = open_for_pull(location, project_root, report_id)
    except LocationError:  # nothing published there yet
        return None
    if storage.stat(MANIFEST) is None:
        return None
    held = json.loads(storage.read(MANIFEST)).get("report_id")
    return None if held is None else str(held)
