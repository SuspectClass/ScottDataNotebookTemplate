"""`poe data`: publish the report's input data to a location, and fetch it back.

    poe data push --to source-data            # the files the report's inputs match, with a confirmation
    poe data push --dry-run                   # what would be uploaded; nothing is written
                                              # (inputs the run recorded as `link` are recorded as URLs, not uploaded)
    poe data pull --from source-data          # into ../data (a new or empty folder), every file checked
    poe data pull --for-publication ../pulled/synthetic-voting   # the data that pulled publication was made from

Without --to / --from, the `data` of the location that declares the report is used.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .. import labels
from civic_notebook_tools.provenance.run_manifest import read_manifest
from .base import LocationError, StorageError
from .cli import default_source, report_settings
from .links import folder_link
from .data import DATA_PUBLICATION, files_of_run, plan_data, preview_data, publish_data, pull_data, version_matching
from .locations import Location, data_location, load_locations, open_for_pull, open_for_push
from .publication import MANIFEST, PublishError, resolve_version


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="data", description=__doc__,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    root.add_argument("--project-root", type=Path, default=Path.cwd(),
                      help="Explicit project root; defaults to the invocation directory")
    root.add_argument("--config", type=Path, default=Path("config/reports.toml"),
                      help="Report config, relative to the project root (default: config/reports.toml)")
    root.add_argument("--report", help="Report id (needed when there are several reports)")
    commands = root.add_subparsers(dest="command", required=True)
    push = commands.add_parser("push", help="Publish the input files a run read")
    push.add_argument("--from", dest="source", type=Path,
                      help="Sealed export folder of the run (default: the report's exports, <output_root>/<report id>)")
    push.add_argument("--to", help="Location name, or a folder (default: the `data` of the report's location)")
    push.add_argument("--yes", action="store_true", help="Do not ask for confirmation")
    push.add_argument("--dry-run", action="store_true",
                      help="List what would be uploaded and what is unchanged; write nothing")
    push.add_argument("--pin", action=argparse.BooleanOptionalAction, default=True,
                      help="Keep every published version from being expired by the host (default: on)")
    pull = commands.add_parser("pull", help="Fetch published input data, checked against its sha256")
    pull.add_argument("--from", dest="source", help="Location name, or a folder (default: the `data` of the report's location)")
    pull.add_argument("--to", dest="destination", type=Path,
                      help="New or empty folder to fill (default: the report's data folder)")
    which = pull.add_mutually_exclusive_group()
    which.add_argument("--version", help="An earlier data publication: its version, or its date and time")
    which.add_argument("--for-publication", dest="publication", type=Path, metavar="FOLDER",
                       help="A pulled publication: fetch the version of the data its manifest's inputs match")
    return root


def report_data(report_id: str, locations: dict[str, Location], option: str) -> str:
    """The `data` location of the location that declares the report."""
    named = sorted({location.data for location in locations.values() if location.report == report_id and location.data})
    if len(named) == 1:
        return named[0]
    why = (f"the locations of {report_id!r} name different data locations ({', '.join(named)})" if named else
           f"no location that declares report = {report_id!r} has a `data` entry")
    raise LocationError(f"No location given, and {why}; name one with {option}")


def confirmed(question: str) -> bool:
    if not sys.stdin.isatty():
        print("error: not asking for confirmation without a terminal; pass --yes to publish", file=sys.stderr)
        return False
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def main(argv: list[str] | None = None) -> int:
    from ..snapshot_adapter import SnapshotAdapter  # heavy, and only this command needs it

    args = parser().parse_args(argv)
    project_root = args.project_root.resolve()
    config = project_root / args.config
    try:
        report = args.report
        if report is None and args.command == "pull" and args.publication:
            report = (read_manifest(args.publication) or {}).get("report_id")
        report_id, exports = report_settings(project_root, args.config, report)
        locations = load_locations(config)
        named = args.to if args.command == "push" else args.source
        location = data_location(named or report_data(report_id, locations, "--to" if args.command == "push" else "--from"),
                                 locations)
        adapter = SnapshotAdapter(project_root, str(args.config), report_id, read_defaults=False)  # only its folders are needed
        data_dir = adapter.input_directory(adapter.reports[0])
        if args.command == "push":
            run = args.source or default_source(exports)
            manifest = read_manifest(run)
            if manifest is None:
                raise PublishError(f"Not a sealed export folder (no {MANIFEST}): {run}")
            if manifest.get("report_id") not in (None, report_id):
                raise PublishError(f"{run} was made by the report {manifest['report_id']!r}, not {report_id!r}")
            links = {name: info.get("download_url", "") for name, info in (manifest.get("input_sources") or {}).items()
                     if info.get("type") == "link"}
            table = adapter.reports[0].input_sources
            if table and table not in manifest.get("inputs", {}):
                raise PublishError(f"{run} does not list {table} among its inputs (it was sealed before the report "
                                   "named that table), so it does not say which inputs are links: pushing it would "
                                   "upload every input, large ones included. Run the report again, then push.")
            files = plan_data(data_dir, files_of_run(manifest, data_dir), links)
            megabytes = sum(f.size for f in files if f.url is None) / 1_000_000
            n_links = sum(f.url is not None for f in files)
            linked = f"; {n_links} link(s) recorded as URLs, not stored" if n_links else ""
            if args.dry_run:
                storage, label = open_for_push(location, project_root, report_id)
                result = preview_data(files, storage)
                for path in result.written:
                    print(f"would write: {path}")
                print("\nDry run: nothing was published")
                labels.show(("Data", data_dir), ("Location", f"{location.name} ({label})" if location.name else label), ("Link", folder_link(storage)),
                            ("Files", f"{len(files)} ({megabytes:,.1f} MB; {len(result.written)} would be written, "
                                      f"{len(result.unchanged)} unchanged{linked})"),
                            ("Not in this data", ", ".join(result.orphaned) if result.orphaned else None))
                return 0
            if not args.yes and not confirmed(f"Publish {len(files) - n_links} data file(s) ({megabytes:,.1f} MB) from "
                                              f"{data_dir.resolve()} to {location.name or location.url}{linked}?"):
                print("Nothing was published.")
                return 1
            storage, label = open_for_push(location, project_root, report_id)
            result = publish_data(files, storage, report=report_id, pin=args.pin)
            labels.show(("Data", data_dir), ("Location", f"{location.name} ({label})" if location.name else label), ("Link", folder_link(storage)),
                        ("Files", f"{len(files)} ({megabytes:,.1f} MB; {len(result.written)} written, "
                                  f"{len(result.unchanged)} unchanged{linked})"),
                        ("No longer published", ", ".join(result.orphaned) if result.orphaned else None))
            return 0
        storage, label = open_for_pull(location, project_root, report_id, record=DATA_PUBLICATION)
        destination = args.destination or data_dir
        version = resolve_version(storage, args.version, record=DATA_PUBLICATION) if args.version else None
        if args.publication:
            manifest = read_manifest(args.publication)
            if manifest is None:
                raise PublishError(f"Not a pulled publication (no {MANIFEST}): {args.publication}")
            version = version_matching(storage, manifest["inputs"])
        pulled = pull_data(storage, destination, version=version, say=lambda line: print(line, file=sys.stderr))
        labels.show(("Location", f"{location.name} ({label})" if location.name else label), ("Link", folder_link(storage)), ("Data", destination),
                    ("Files", f"{pulled.files} ({pulled.bytes:,} bytes), every file matched its published hash"))
        return 0
    except StorageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
