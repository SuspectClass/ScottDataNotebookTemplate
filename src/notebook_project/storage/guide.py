"""The publication a guide tells readers to reproduce, found before a run starts.

    [reports.<id>]
    guide_location = "drive"    # the location whose publication the guide's reproduce command points at

A report with none has no guide location: there is no project-wide default, which would name one report's
publication in another's guide. `reports.local.toml` may repeat a report's table to change
its `guide_location` on this computer, and nothing else of a report.

For a location updated in place (mode `update`), its `publication.json` keeps one address however often it is
pushed to. A location that makes a new folder per push (mode `new`) names the snapshot it will make next, through a
reservation (`reservations.py`). On Google Drive an address exists only once the file does, so
`poe publications reserve` creates an empty one first.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

from civic_notebook_tools.project.registry import report_entries

from . import local
from .base import LocationError
from .bootstrap import REPOSITORY, command
from .locations import Location, held_report, load_locations, local_overrides, open_for_pull, open_for_push, open_reserved, storage_setting
from .reservations import find, is_unused, require_state_file
from .publication import PUBLICATION


PARAMETER = "REPRODUCE_PUBLICATION"  # the notebook parameter that holds `guide_publication`


LOCAL_REPORT_KEYS = {"guide_location"}  # what reports.local.toml may change of a report


def _reports(path: Path) -> dict[str, dict]:
    """The report tables of a config file, by id (none if the file is missing)."""
    if not path.is_file():
        return {}
    with path.open("rb") as stream:
        config = tomllib.load(stream)
    return {entry["id"]: entry for entry in report_entries(config)} if "reports" in config else {}


def guide_location(config: Path, report_id: str) -> str | None:
    """The name of the location the guide's reproduce command points at, if the report has one.

    It is the report's `guide_location` in `config/reports.toml`, unless `config/reports.local.toml` gives that
    report another. A `[storage] guide_location` is refused, because it would give every report without its own
    one the same publication. The local file may change nothing else of a report, so a published run is still made from what the tracked configuration says.
    """
    tracked = _reports(config)
    local = _reports(local_overrides(config))
    for table, entry in local.items():
        if unknown := sorted(set(entry) - LOCAL_REPORT_KEYS - {"id"}):
            raise LocationError(f"reports.local.toml may change only {', '.join(sorted(LOCAL_REPORT_KEYS))} of a report, "
                                f"not {', '.join(unknown)} (report {table!r})")
        if table not in tracked:
            raise LocationError(f"reports.local.toml names report {table!r}, which is not in config/reports.toml")
    name = {**tracked.get(report_id, {}), **local.get(report_id, {})}.get("guide_location")
    if storage_setting(config, "guide_location") is not None:
        raise LocationError("[storage] guide_location is no longer used: it named one publication for every report without "
                            "its own. Remove it, and give each report that needs a guide location a `guide_location` in its "
                            "[reports.<id>] table")
    return None if name is None else str(name)


def snapshot_publication(config: Path, project_root: Path, report_id: str, location: Location) -> str:
    """The publication of the snapshot a location will make next: the one its reservation holds (see
    `reservations.py`). Refuses if there is none, or a push has used it."""
    advice = (f"{location.name} has no unused reservation for its next snapshot: run "
              f"`poe publications reserve --to {location.name}`, or remove guide_location")
    state = require_state_file(config, project_root)
    reservation = find(state, report_id, location.name)
    if reservation is None or reservation.used or reservation.url != location.url:
        raise LocationError(advice)
    storage, _ = open_reserved(location, project_root, reservation.folder)
    if not is_unused(storage):
        raise LocationError(advice + " (the reserved folder already holds a publication)")
    return reservation.publication


def guide_publication(config: Path, project_root: Path, report_id: str) -> str:
    """What the reproduce script is given to find that location's publication, or "" if the report names none.
    Refuses, before anything long is started, if the address does not exist yet."""
    name = guide_location(config, report_id)
    if name is None:
        return ""
    locations = load_locations(config)
    if name not in locations:
        raise LocationError(f"guide_location of report {report_id!r} names {name!r}, which is not defined under [locations]")
    location = locations[name]
    if location.report not in (None, report_id):
        raise LocationError(f"guide_location of report {report_id!r} names {name!r}, "
                            f"which holds the report {location.report!r}")
    held = held_report(location, project_root, report_id)
    # Only another report of this project: after a rename the location holds the old id until `push --replaces`.
    if held != report_id and held in _reports(config):
        raise LocationError(f"guide_location of report {report_id!r} names {name!r}, which holds a publication of the "
                            f"report {held!r}; give this report a location of its own")
    if location.mode == "new":
        return snapshot_publication(config, project_root, report_id, location)
    advice = (f"{name} has no publication or reservation yet: run `poe publications reserve --to {name}`, "
              "or remove guide_location")
    try:
        storage, _ = open_for_pull(location, project_root, report_id)
    except LocationError as error:
        if local.parse_url(location.url) is None:
            raise LocationError(advice) from error
        storage, _ = open_for_push(location, project_root, report_id)  # a folder on this computer needs no reserving
    entry = storage.stat(PUBLICATION)
    reference = storage.reference(entry.id if entry else PUBLICATION) if entry or not storage.assigns_ids_on_create else None
    if reference is None:
        raise LocationError(advice)
    return reference


def reproduce_section(publication: str, ref: str) -> str:
    """The guide's "Reproducibility check" section, or "" when the run was not given a publication to point at.

    `publication` is the notebook parameter `REPRODUCE_PUBLICATION`, and `ref` is the tag of this repository that
    holds the hosted script, so the guide's text does not change from one commit to the next. The wording is a
    skeleton: a project makes it its own.
    """
    if not publication:
        return ""
    return (
        "### Reproducibility check\n\n"
        "Anyone can rerun this report from the code and data it was made from and check that the new outputs "
        f"match the published ones. Once the [prerequisites](https://github.com/{REPOSITORY}#prerequisites) are "
        "installed, run this in a terminal:\n\n"
        f"```\n{command(ref, publication)}\n```\n\n"
        "It downloads the published report, the code that produced it and the input data, installs the code's "
        "locked environment, reruns the analysis and compares the results. It ends by saying whether the outputs "
        "are identical."
    )
