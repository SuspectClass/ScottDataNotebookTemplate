"""`poe publications`: publish a sealed export folder, fetch one back, and look after a location.

    poe publications --report demo push            # the location that declares the report, from its exports
    poe publications push --to official           # a named location (see config/reports.toml)
    poe publications --report ID push             # the location that declares `report = "ID"`
    poe publications pull --from official --to ../pulled/synthetic-voting
    poe publications list --at official            # its publications, newest first (also the default)
    poe publications snapshots --at releases       # the snapshot folders of a "new" location, newest first
    poe publications verify --at official          # check it against its publication.json (and note extra files)
    poe publications verify --at releases --snapshot synthetic-voting-20261205T170205Z
    poe publications rollback v2 --at official     # a version from `list`, or the start of its date and time
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from .. import labels
from ..config import load_reports, output_directory
from civic_notebook_tools.provenance.run_manifest import read_manifest
from .base import Entry, LocationError, Storage, StorageError
from .bootstrap import command, script_url
from .data import DATA_PUBLICATION
from .links import folder_link
from .locking import published_paths, set_locks, unlocked
from .preflight import (Opener, commit_not_pushed, data_differences, head_commit, not_readable_anonymously, record_of,
                        script_not_fetchable)
from . import reservations
from .locations import (Location, data_location, finish_reserved, load_locations, open_for_pull, open_for_push,
                        open_reserved, reserve_snapshot, resolve, snapshot_names, stamp)
from .publication import (MANIFEST, PUBLICATION, PublishError, is_reserved, reserve, history, plan_folder, publish, resolve_version, rollback,
                          unlisted_files, verify)
from .pull import pull


def git_remote(code_dir: Path) -> str | None:
    """The origin URL as https, so a bootstrap can clone it without credentials."""
    done = subprocess.run(["git", "remote", "get-url", "origin"], cwd=code_dir, capture_output=True, text=True)
    url = done.stdout.strip()
    if done.returncode or not url:
        return None
    if match := re.fullmatch(r"(?:ssh://)?git@([^:/]+)[:/](.+)", url):
        url = f"https://{match.group(1)}/{match.group(2)}"
    return url


def report_settings(project_root: Path, config: Path, report: str | None) -> tuple[str, Path]:
    """The report id and the folder its runs write their exports to (`<output_root>/<report id>`)."""
    reports = [entry for entry in load_reports(project_root, str(config)) if report in (None, entry.id)]
    if not reports:
        raise StorageError(f"Unknown report: {report}")
    if len(reports) > 1:
        raise StorageError(f"Which report? Give --report ({', '.join(entry.id for entry in reports)}), or name a location "
                           "that declares one with report = \"<id>\"")
    return reports[0].id, output_directory(project_root, reports[0])


def default_source(exports: Path) -> Path:
    """The report's exports folder, if a run sealed it."""
    if not (exports / MANIFEST).is_file():
        raise PublishError(f"Nothing sealed to publish: no {MANIFEST} in {exports}; run `poe execute` first")
    return exports


# The option that names the location, per subcommand (`pull` uses --to for its destination).
LOCATION_OPTION = {"push": "--to", "reserve": "--to", "pull": "--from",
                   "list": "--at", "snapshots": "--at", "verify": "--at", "rollback": "--at",
                   "lock": "--at", "unlock": "--at"}


def locate(command: str, report: str | None, choice: str | None, locations: dict[str, Location]
           ) -> tuple[str | None, str]:
    """The report and location a command is for, each filled in from the other where a location declares `report`.

    A named location that declares a report supplies it, and a `--report` that is given must be that one. With only
    `--report`, the location is the one that declares it. With neither there is nothing to go on: no location is
    picked for you. A folder given directly is taken as it is.
    """
    if choice is not None:
        held = locations[choice].report if choice in locations else None
        if held and report not in (None, held):
            raise LocationError(f"Location {choice!r} holds the report {held!r}, not {report!r}")
        return report or held, choice
    option = LOCATION_OPTION[command]
    if report is None:
        defined = ", ".join(sorted(locations)) or "none"
        raise LocationError(f"Which location? Give {option} (defined: {defined}), or --report to use the location "
                            "that declares it")
    holders = [name for name, location in locations.items() if location.report == report]
    if len(holders) == 1:
        return report, holders[0]
    if holders:
        raise LocationError(f"Several locations declare the report {report!r} ({', '.join(holders)}); "
                            f"choose one with {option}")
    raise LocationError(f"No location declares the report {report!r}; name one with {option}, or add "
                        f"report = {report!r} to a location")


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="publications", description=__doc__,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    root.add_argument("--project-root", type=Path, default=Path.cwd(),
                      help="Explicit project root; defaults to the invocation directory")
    root.add_argument("--config", type=Path, default=Path("config/reports.toml"),
                      help="Report config, relative to the project root (default: config/reports.toml)")
    root.add_argument("--report", help="Report id (default: the one the location declares)")
    commands = root.add_subparsers(dest="command")
    push = commands.add_parser("push", help="Publish the sealed exports folder to a location")
    push.add_argument("--from", dest="source", type=Path,
                      help="Sealed export folder (default: the report's exports, <output_root>/<report id>)")
    push.add_argument("--to", help="Location name, or a folder (default: the location that declares --report)")
    push.add_argument("--allow-dirty", action="store_true", help="Publish a run made from an unclean Git tree")
    push.add_argument("--strict", action="store_true", help="Refuse if the folder holds files its manifest does not list")
    push.add_argument("--pin", action=argparse.BooleanOptionalAction, default=True,
                      help="Keep every published version from being expired by the host (default: on)")
    push.add_argument("--replaces", metavar="OLD_ID",
                      help="Publish over the publication of OLD_ID, the earlier id of a renamed report")
    reserved = commands.add_parser("reserve", help="Create the empty publication that a guide can name before anything is published")
    reserved.add_argument("--to", help="Location name, or a folder (default: the location that declares --report)")
    pulled = commands.add_parser("pull", help="Fetch a published folder, checked against its publication")
    pulled.add_argument("--from", dest="source", help="Location name, or a folder (default: the location that declares --report)")
    pulled.add_argument("--to", dest="destination", type=Path, required=True, help="New or empty folder to fill")
    pulled.add_argument("--snapshot", help="A snapshot folder of a `new` location (default: the newest; see `snapshots`)")
    pulled.add_argument("--version", help="An earlier publication: its version, or its date and time (see `list`)")
    listed = commands.add_parser("list", help="List a location's publications, newest first")
    listed.add_argument("--at", help="Location name, or a folder (default: the location that declares --report)")
    listed.add_argument("--snapshot", help="A snapshot folder of a `new` location (default: the newest)")
    snapshots = commands.add_parser("snapshots", help="List the snapshot folders of a `new` location, newest first")
    snapshots.add_argument("--at", help="Location name, or a folder (default: the location that declares --report)")
    verified = commands.add_parser("verify", help="Check a location against its publication.json")
    verified.add_argument("--at", help="Location name, or a folder (default: the location that declares --report)")
    verified.add_argument("--snapshot", help="A snapshot folder of a `new` location (default: the newest)")
    rolled = commands.add_parser("rollback", help="Make a location match an earlier publication")
    rolled.add_argument("version", help="The publication to restore: its version, or its date and time (see `list`)")
    rolled.add_argument("--at", help="Location name, or a folder (default: the location that declares --report)")
    rolled.add_argument("--pin", action=argparse.BooleanOptionalAction, default=True,
                        help="Keep every restored version from being expired by the host (default: on)")
    for name, text in (("lock", "Lock every published file of a location against edits (Google Drive)"),
                       ("unlock", "Unlock every published file of a location, to edit it by hand")):
        locking = commands.add_parser(name, help=text)
        locking.add_argument("--at", help="Location name, or a folder (default: the location that declares --report)")
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    project_root = code_dir = args.project_root.resolve()  # the code and the project are one folder here
    config = project_root / args.config
    try:
        locations = load_locations(config)
        command = args.command or "list"
        attribute = {"--to": "to", "--from": "source", "--at": "at"}[LOCATION_OPTION[command]]
        report, choice = locate(command, args.report, getattr(args, attribute, None), locations)
        setattr(args, attribute, choice)
        report_id, output_dir = report_settings(project_root, args.config, report)
        if command == "push":
            return run_push(args, resolve(args.to, locations), locations, project_root, report_id, output_dir,
                            code_dir, config)
        if command == "reserve":
            return run_reserve(resolve(args.to, locations), project_root, report_id, config)
        if command == "pull":
            return run_pull(args, resolve(args.source, locations), project_root, report_id)
        location = resolve(getattr(args, "at", None), locations)
        if command == "rollback":
            return run_rollback(args, location, project_root, report_id)
        if command == "snapshots":
            return run_snapshots(location, project_root, report_id)
        if command in ("lock", "unlock"):
            return run_lock(command == "lock", location, project_root, report_id)
        snapshot = getattr(args, "snapshot", None)
        if command == "verify":
            return run_verify(location, project_root, report_id, snapshot)
        return run_list(location, project_root, report_id, snapshot)
    except StorageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


def published_data(location: Location, locations: dict[str, Location], project_root: Path, report_id: str
                   ) -> tuple[Location, Storage, Entry] | None:
    """The data location `location` names, its storage and its `data-publication.json`, if it names one."""
    if location.data is None:
        return None
    where = data_location(location.data, locations)
    storage, _ = open_for_pull(where, project_root, report_id, record=DATA_PUBLICATION)  # refuses if none is published
    record = storage.stat(DATA_PUBLICATION)
    if record is None:
        raise LocationError(f"{location.data} has no published data; run `poe data push --to {location.data}` first")
    return where, storage, record


def data_pointer(where: Location, storage: Storage, record: Entry) -> dict[str, str]:
    """What a publication records so someone with only it can find its input data: the data location, its
    `data-publication.json`, and where its files are downloaded from (`{id}` stands for a file's id)."""
    template = storage.download_url("{id}")
    return {"url": where.url, "record_id": record.id, **({"download_url": template} if template else {})}


def reproduce_warnings(source: Path, ref: str, data: tuple[Location, Storage, Entry] | None, code_dir: Path,
                       opener: Opener | None = None, reference: str | None = None) -> list[str]:
    """What would stop the line that reproduces `source` from nothing (with the script at `ref`) working for someone
    else."""
    manifest = read_manifest(source) or {}
    notes = []
    run_commit = manifest.get("git", {}).get("commit", "")
    for commit, what in ((run_commit, "the run was made from"), (ref, "the script is fetched from")):
        if commit != run_commit or what.startswith("the run"):  # one sentence when they are the same commit
            if unpushed := commit_not_pushed(code_dir, commit, what):
                notes.append(unpushed)
    if missing := script_not_fetchable(script_url(ref), opener):
        notes.append(missing)
    named = manifest.get("parameters", {}).get("REPRODUCE_PUBLICATION")
    if named and reference and named != reference:
        notes.append(f"the report's guide tells readers to reproduce {named}, which is not the publication just "
                     f"pushed ({reference})")
    urls: dict[str, str] = {}
    if data is None and manifest.get("inputs"):
        notes.append("the run read input files but no data is published for it, so the line cannot fetch them "
                     "(publish them with `poe data push`, and name that location with `data = \"<name>\"` on this one)")
    if data is not None:
        _, storage, record = data
        notes += data_differences(manifest.get("inputs", {}), record_of(storage.read(DATA_PUBLICATION)))
        if (data_url := storage.download_url(record.id)) is not None:
            urls["The published data"] = data_url
    return [note[0].upper() + note[1:] for note in notes] + not_readable_anonymously(urls, opener)


def reserved_for(source: Path, location: Location, config: Path, project_root: Path, report_id: str
                 ) -> tuple[Path, reservations.Reservation] | None:
    """The reservation a run's guide names, if it is one of this snapshot location's: the folder it will be published
    into. Refuses if a push has already filled it in."""
    state = reservations.state_file(config, project_root)
    reservation = reservations.find(state, report_id, location.name) if location.mode == "new" else None
    named = (read_manifest(source) or {}).get("parameters", {}).get("REPRODUCE_PUBLICATION")
    if state is None or reservation is None or not named or named != reservation.publication:
        return None
    if reservation.used or not reservations.is_unused(open_reserved(location, project_root, reservation.folder)[0]):
        raise LocationError(f"The report's guide names the reserved publication {named}, but the snapshot "
                            f"{reservation.used or 'it was reserved for'} has already been published there; "
                            "run the report again with a new reservation (`poe publications reserve`)")
    return state, reservation


def run_push(args, location, locations, project_root, report_id, output_dir, code_dir, config) -> int:
    source = args.source or default_source(project_root / output_dir)
    made_by = (read_manifest(source) or {}).get("report_id")
    if made_by not in (None, report_id):  # e.g. the newest run is another report's: refuse rather than publish it as this one
        raise PublishError(f"{source} was made by the report {made_by!r}, not {report_id!r}; "
                           f"name the report with --report, or the run's exports with --from")
    plan_folder(source, allow_dirty=args.allow_dirty, strict=args.strict)  # refuse before creating anything
    found = published_data(location, locations, project_root, report_id)  # refuses before anything is written
    data = data_pointer(*found) if found else None
    reserved = reserved_for(source, location, config, project_root, report_id)
    storage, label = (open_reserved(location, project_root, reserved[1].folder) if reserved
                      else open_for_push(location, project_root, report_id))
    result = publish(source, storage, git_remote=git_remote(code_dir), data=data, pin=args.pin,
                     allow_dirty=args.allow_dirty, strict=args.strict, replaces=args.replaces,
                     copies=location.copies, ignore=location.ignore)
    if reserved:  # the folder now holds the snapshot: name it for that, and record that it is used
        state, reservation = reserved
        name = finish_reserved(location, project_root, reservation.folder, report_id)
        entries = reservations.load(state)
        entries[(report_id, location.name)] = replace(reservation, used=name)
        reservations.save(state, entries)
        label = f"{label.rsplit('/', 1)[0]}/{name}" if "/" in label else label
    publication, ref = storage.stat(PUBLICATION), head_commit(code_dir)
    reference = storage.reference(publication.id) if publication else None
    labels.show(
        ("Exports", source),
        ("Location", f"{location.name} ({label})" if location.name else label), ("Link", folder_link(storage)),
        ("Files", f"{len(result.written) + len(result.unchanged)} ({len(result.written)} written, "
                  f"{len(result.unchanged)} unchanged)"),
        ("Also published as", ", ".join(result.copied) if result.copied else None),
        ("Not published", ", ".join(result.strays) + " (not in the manifest)" if result.strays else None),
        ("No longer published", ", ".join(result.orphaned) if result.orphaned else None))
    if ref and reference:
        print(f"Reproduce from nothing:\n  {command(ref, reference)}")
        if warnings := reproduce_warnings(source, ref, found, code_dir, reference=reference):
            print(labels.lines(*[("Warning", note) for note in warnings]))
    return 0


def run_reserve_snapshot(location: Location, project_root: Path, report_id: str, config: Path) -> int:
    """Reserve the folder of the next snapshot of a `new` location, so that snapshot's guide can name it."""
    if location.name is None:
        raise LocationError("Reserving a snapshot needs a location with a name from [locations], "
                            "because reservations are recorded under it")
    state = reservations.require_state_file(config, project_root)
    entries = reservations.load(state)
    key = (report_id, location.name)
    held = entries.get(key)
    if held and not held.used and held.url == location.url:
        storage, label = open_reserved(location, project_root, held.folder)
        if reservations.is_unused(storage):
            labels.show(("Location", f"{location.name} ({label})"), ("Link", folder_link(storage)),
                        ("Publication", held.publication), ("Result", "already reserved"))
            return 0
    storage, folder = reserve_snapshot(location, project_root, report_id)
    entry = reserve(storage)
    publication = storage.reference(entry.id if entry else PUBLICATION)
    if publication is None:
        raise LocationError(f"{location.name} cannot give a reserved folder an address a reader can use")
    entries[key] = reservations.Reservation(publication=publication, folder=folder, url=location.url,
                                            reserved_at=stamp())
    reservations.save(state, entries)
    labels.show(("Location", f"{location.name} ({open_reserved(location, project_root, folder)[1]})"),
                ("Link", folder_link(storage)), ("Publication", publication), ("Reservations", state), ("Result", "reserved"))
    return 0


def run_reserve(location: Location, project_root: Path, report_id: str, config: Path) -> int:
    """Create the empty publication the guide's reproduce command can name, so its address exists before the first push."""
    if location.mode == "new":
        return run_reserve_snapshot(location, project_root, report_id, config)
    storage, label = open_for_push(location, project_root, report_id)
    before = storage.stat(PUBLICATION)
    reserved = before is not None and is_reserved(storage.read(PUBLICATION))
    entry = reserve(storage)
    result = ("nothing to reserve: the address of a folder on this computer is known in advance" if entry is None
              else "already published" if before and not reserved else "already reserved" if before else "reserved")
    labels.show(("Location", f"{location.name} ({label})" if location.name else label), ("Link", folder_link(storage)),
                ("Publication", storage.reference(entry.id if entry else PUBLICATION)),
                ("Result", result))
    return 0


def run_pull(args, location, project_root, report_id) -> int:
    storage, label = open_for_pull(location, project_root, report_id, snapshot=args.snapshot)
    version = resolve_version(storage, args.version) if args.version else None
    result = pull(storage, args.destination, version=version)
    labels.show(("Location", f"{location.name} ({label})" if location.name else label), ("Link", folder_link(storage)), ("Exports", args.destination),
                ("Files", f"{result.files} ({result.bytes:,} bytes), every file matched its published hash"))
    return 0


def run_snapshots(location, project_root, report_id) -> int:
    names = snapshot_names(location, project_root, report_id)
    print("\n".join(names) if names else f"No snapshots of {report_id} at {location.name or location.url}.")
    return 0


def run_list(location, project_root, report_id, snapshot) -> int:
    storage, _ = open_for_pull(location, project_root, report_id, snapshot=snapshot)
    for row in history(storage):
        note = f"  (restored from {row['restored_from']['version']})" if row["restored_from"] else ""
        print(f"{row['published_at']}  {row['files']} files  manifest {row['manifest_sha256'][:10]}  "
              f"{row['version']}{note}")
    return 0


def run_verify(location, project_root, report_id, snapshot) -> int:
    storage, _ = open_for_pull(location, project_root, report_id, snapshot=snapshot)
    problems = verify(storage)
    print("OK: the location matches its publication." if not problems else "\n".join(problems))
    if extra := unlisted_files(storage, location.leave_alone):
        print(f"  in the location but not in its publication: {', '.join(extra)}")
    if not problems and (open_files := unlocked(storage, location.copy_names)):
        print(f"  not locked against edits: {', '.join(open_files)}\n"
              f"  (`poe publications lock --at {location.name or '<location>'}` locks them)")
    return 1 if problems else 0


def run_lock(lock: bool, location: Location, project_root: Path, report_id: str) -> int:
    if location.mode == "new":
        raise LocationError(f"{location.name or location.url} holds snapshots; lock a location that is updated in place")
    storage, label = open_for_pull(location, project_root, report_id, write=True)
    changed = set_locks(storage, lock, location.copy_names)
    state = "locked" if lock else "unlocked"
    rest = len(published_paths(storage, location.copy_names)) - len(changed)
    if not changed:
        summary = f"Every published file of {label} was already {state} ({rest} file(s))."
    else:
        others = f"; the other {rest} already were" if rest else ""
        summary = f"{state.capitalize()} {len(changed)} file(s) of {label}{others}."
    print(summary + ("" if lock else " A push or rollback locks them again; `lock` does too."))
    return 0


def run_rollback(args, location, project_root, report_id) -> int:
    if location.mode == "new":
        raise LocationError(f"{location.name or location.url} holds snapshots, which are never changed; "
                            "roll back a location that is updated in place")
    storage, label = open_for_pull(location, project_root, report_id, write=True)
    version = resolve_version(storage, args.version)
    undone = rollback(storage, version, pin=args.pin, leave_alone=location.leave_alone)
    print(f"Rolled {label} back to {version}: restored {len(undone.restored)} file(s), "
          f"{len(undone.unchanged)} already matched.")
    if undone.orphaned:
        print(f"  left in place but no longer published: {', '.join(undone.orphaned)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
