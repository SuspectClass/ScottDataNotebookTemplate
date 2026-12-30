"""Reservations of the folder a snapshot will be published into, so the snapshot's own guide can name it.

A location that makes a new folder per push (mode `new`) has no address for a publication until the push. A
reservation makes the folder first (on Google Drive an empty `reserved-<time>` folder holding an empty
`publication.json`, renamed to its snapshot name by the push; on a computer the folder the snapshot will be). The
guide then names the reservation's `publication.json`, and the push that publishes into it fills that file in.

Reservations are recorded in a TOML file that `reports.local.toml` names:

    [storage]
    reservations_file = "../published/reservations.toml"   # as a location folder is: ../x is shared by worktrees

    [reservations."synthetic-voting"."drive-snapshots"]        # [reservations."<report id>"."<location name>"]
    publication = "1AbC..."                                 # what the reproduce script is given
    folder = "1XyZ..."                                      # the reserved folder (a Drive id, or a folder name)
    url = "gdrive:161j..."                                  # the location, when it was reserved
    reserved_at = "2026-12-15T04:00:00Z"
    used = "synthetic-voting-20261215T050000Z"                 # once a push has filled it in

There is one reservation for each report and location: the next snapshot's.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import dataclass, fields
from pathlib import Path

from ..config import location_base
from .base import LocationError, Storage
from .locations import storage_setting
from .publication import PUBLICATION, is_reserved

SETTING = "reservations_file"


@dataclass(frozen=True)
class Reservation:
    publication: str
    folder: str
    url: str
    reserved_at: str
    used: str = ""


def state_file(config: Path, project_root: Path) -> Path | None:
    """The file reservations are kept in, if `[storage] reservations_file` names one."""
    setting = storage_setting(config, SETTING)
    if setting is None:
        return None
    path = Path(setting).expanduser()
    return path if path.is_absolute() else (location_base(project_root, path) / path).resolve()


def require_state_file(config: Path, project_root: Path) -> Path:
    path = state_file(config, project_root)
    if path is None:
        raise LocationError(f"Snapshot reservations need a file to be recorded in: set {SETTING} under [storage] in "
                            "config/reports.local.toml (for example ../published/reservations.toml)")
    return path


def load(path: Path) -> dict[tuple[str, str], Reservation]:
    """Every reservation in the file, by (report id, location name). A missing file holds none."""
    if not path.is_file():
        return {}
    with path.open("rb") as stream:
        tables = tomllib.load(stream).get("reservations", {})
    names = {field.name for field in fields(Reservation)}
    return {(report, location): Reservation(**{k: str(v) for k, v in table.items() if k in names})
            for report, by_location in tables.items() for location, table in by_location.items()}


def save(path: Path, entries: dict[tuple[str, str], Reservation]) -> None:
    lines = ["# Snapshot reservations (see notebook_project/storage/reservations.py). Written by `poe publications reserve`.\n"]
    for (report, location), reservation in sorted(entries.items()):
        lines.append(f"\n[reservations.{json.dumps(report)}.{json.dumps(location)}]\n")
        for field in fields(Reservation):
            value = getattr(reservation, field.name)
            if value:
                lines.append(f"{field.name} = {json.dumps(value)}\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text("".join(lines), encoding="utf-8")
    temporary.replace(path)


def find(path: Path | None, report_id: str, location: str | None) -> Reservation | None:
    if path is None or location is None:
        return None
    return load(path).get((report_id, location))


def is_unused(storage: Storage) -> bool:
    """Nothing but the placeholder (or nothing at all) is in the reserved folder."""
    return storage.stat(PUBLICATION) is None or is_reserved(storage.read(PUBLICATION))
