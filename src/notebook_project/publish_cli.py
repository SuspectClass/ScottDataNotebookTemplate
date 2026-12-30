"""`poe build-and-publish` and `poe reproduce-published`: the publish and check cycle as single commands.

    poe build-and-publish --to official [--report ID] [--skip-build] [--dry-run] [--yes]
        [--no-compare-published] [--no-push-data] [--no-check-reproduce] [--allow-extra-files]
    poe build-and-publish --all [--skip-report ID ...]
    poe build-and-publish --report ID --report ID ...
    poe reproduce-published --from official [--report ID] [--dir DIR] [--keep]

`build-and-publish` does every check it has unless an option turns one off. It checks what it can first, runs
`clean-exports` and `execute`, then:

- compares what is about to be published with what the location holds now, and asks before going on if the files
  differ, or if they match but were made from something else (commit, inputs, ...). If nothing at all changed,
  nothing is pushed.
- publishes the input data to the location's `data` location (asking first); with `--no-push-data`, checks instead
  that the data already published holds the run's inputs, and asks if it does not.
- pushes the report, refusing an exports folder with files the run did not record, and verifies the location.
- runs `reproduce-published`, also when nothing was pushed: it pulls the publication back, reruns the report from
  this checkout and compares; it never moves the checkout (a publication made at another commit is rerun anyway,
  with a note that names the commit).

`--yes` runs the same checks and prints the same results, asks nothing, and publishes even if nothing changed.
A location that declares `report = "<id>"` supplies the report; otherwise give `--report` when more than one
report is configured.

With `--all`, or `--report` more than once, the reports are done one at a time, each to its `guide_location`; `--all`
takes every report that has one. If one fails or is declined, the rest are not started, and the command that
finishes the job is printed.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import shlex
import shutil
import sys
import tempfile
from collections.abc import Callable
from functools import partial
from pathlib import Path

from . import cli, compare, reproduce
from .compare import CompareError, compare_exports, sealed_manifest
from .compare import report as comparison_text
from .config import load_reports, output_directory
from civic_notebook_tools.provenance.git_provenance import git_state
from civic_notebook_tools.provenance.lockcheck import require_locked_environment
from civic_notebook_tools.gdrive import gdrive_google
from civic_notebook_tools.storage import cli as publications_cli
from civic_notebook_tools.storage import data_cli
from civic_notebook_tools.storage.base import NothingPublished, StorageError
from civic_notebook_tools.storage.data import DATA_PUBLICATION, version_matching
from civic_notebook_tools.storage.guide import guide_location
from civic_notebook_tools.storage.locations import Location, data_location, held_report, load_locations, open_for_pull, resolve
from civic_notebook_tools.storage.publication import PUBLICATION, PublishError, is_reserved, plan_folder
from civic_notebook_tools.storage.pull import pull
from .commands import DATA, PUBLICATIONS
from civic_notebook_tools.snapshot.temporary import unusable_tmpdir


def google_ready() -> bool:
    """Whether the Google packages are installed and a sign-in has been saved (nothing is sent to Google)."""
    return importlib.util.find_spec("googleapiclient") is not None and gdrive_google.TOKEN_FILE.is_file()


def refuse(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 2


def common(parser: argparse.ArgumentParser, *, report: bool = True) -> None:
    if report:
        parser.add_argument("--report", help="Report id; needed only when the location does not say which")
    parser.add_argument("--project-root", type=Path, default=Path.cwd(), help="Project root (default: the current directory)")
    parser.add_argument("--config", default="config/reports.toml",
                        help="Report config, relative to the project root (default: config/reports.toml)")


def locate(command: str, report: str | None, choice: str | None, root: Path, config: str
           ) -> tuple[str, str, Location]:
    """The report, the location's name (or folder) and the location, as `poe publications` would find them."""
    locations = load_locations(root / config)
    reports = [entry.id for entry in load_reports(root, config)]
    report, choice = publications_cli.locate(command, report, choice, locations)
    location = resolve(choice, locations)
    if report is None:
        if len(reports) != 1:
            option = publications_cli.LOCATION_OPTION[command]
            raise StorageError(f"Which report? Give --report ({', '.join(reports)}), or add report = \"<id>\" to the "
                               f"location named by {option}")
        report = reports[0]
    if report not in reports:
        raise StorageError(f"Unknown report: {report} (known: {', '.join(reports)})")
    return report, str(choice), location


def occupied(folder: str | None) -> bool:
    path = Path(folder) if folder else None
    return path is not None and path.exists() and (not path.is_dir() or any(path.iterdir()))


def pull_published(location: Location, root: Path, report: str, destination: Path) -> bool:
    """Download what the location publishes now into `destination`; False if nothing is published there."""
    try:
        storage, _ = open_for_pull(location, root, report)
    except NothingPublished:
        return False
    if is_reserved(storage.read(PUBLICATION)):
        return False
    pull(storage, destination)
    return True


def exports_folder(root: Path, config: str, report: str) -> Path:
    """The report's exports folder, `<output_root>/<report id>`."""
    return next(output_directory(root, entry) for entry in load_reports(root, config) if entry.id == report)


def as_published(folder: Path, destination: Path) -> Path:
    """A copy of `folder` holding only the manifest and the files `publications push` would send."""
    plan = plan_folder(folder)
    destination.mkdir(parents=True)
    (destination / "manifest.json").write_bytes(plan.manifest_bytes)
    for file in plan.files:
        target = destination / file.path
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(file.source, target)
    return destination


def check_exports(root: Path, config: str, report: str, *, allow_extra: bool) -> int:
    """Refuse before anything is published what `publications push` would refuse after the data is."""
    try:
        plan_folder(exports_folder(root, config, report), strict=not allow_extra)
    except StorageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


def compare_published(location: Location, root: Path, config: str, report: str, plan: dict[str, bool], *,
                      yes: bool) -> int:
    """Compare the run with what is published; set `plan["publish"]` to False if it should not be pushed.

    Returns 1, stopping everything, only when different files are declined.
    """
    candidate = exports_folder(root, config, report)
    review = candidate.parent / "reviews" / f"{report}-vs-published.html"
    try:
        with tempfile.TemporaryDirectory(prefix="published-") as scratch:
            published = Path(scratch) / "published"
            if not pull_published(location, root, report, published):
                print("Nothing is published there yet, so there is nothing to compare with.")
                return 0
            review.parent.mkdir(parents=True, exist_ok=True)
            comparison = compare_exports(published, as_published(candidate, Path(scratch) / "to-publish"),
                                         project_root=root, review=review)
            print(comparison_text(comparison, review=review, names=("published", "to publish")))
    except (CompareError, StorageError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    if comparison.differences:
        if yes or data_cli.confirmed("The files differ from what is published. Go on?"):
            return 0
        print("Nothing was published.")
        return 1
    changed = [row.name for row in comparison.provenance if not row.same]
    if yes:
        return 0
    if not changed:
        print("Nothing changed since it was published, so nothing is pushed.")
    elif data_cli.confirmed(f"The files are identical, but the {', '.join(changed)} differ. "
                            "Publish to update the record?"):
        return 0
    else:
        print("Nothing is pushed.")
    plan["publish"] = False
    return 0


def check_data(location: Location, root: Path, config: str, report: str, *, yes: bool) -> int:
    """Whether the data already published holds every input of the run, for a publish that does not push it."""
    try:
        inputs = sealed_manifest(exports_folder(root, config, report))["inputs"]
        locations = load_locations(root / config)
        storage, _ = open_for_pull(data_location(location.data, locations), root, report, record=DATA_PUBLICATION)
        version_matching(storage, inputs)
    except PublishError as error:  # no published version has these inputs
        print(f"warning: {error}. The publication could not be reproduced from the published data.", file=sys.stderr)
        if yes or data_cli.confirmed("Publish the report anyway?"):
            return 0
        print("The report was not published.")
        return 1
    except (CompareError, StorageError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print("The published data holds every input of this run.")
    return 0


def warn_shared_data(root: Path, config: str, reports: list[str]) -> None:
    """Warn where reports publish their input data to one location: each push replaces its list of files."""
    locations = load_locations(root / config)
    users: dict[str, list[str]] = {}
    for entry in load_reports(root, config):
        where = guide_location(root / config, entry.id)
        if where in locations and (data := locations[where].data):
            users.setdefault(data, []).append(entry.id)
    for data, sharing in users.items():
        if len(sharing) > 1 and set(sharing) & set(reports):
            print(f"warning: {' and '.join(sharing)} publish their input data to the same location, {data}. A data "
                  "push for one replaces the list of files the other needs; give each its own data location.",
                  file=sys.stderr)


def chosen_reports(args: argparse.Namespace, root: Path) -> list[str]:
    """The reports of a run over several: those named, or with `--all` every one with a `guide_location`."""
    known = [entry.id for entry in load_reports(root, args.config)]
    if unknown := [name for name in [*args.report, *args.skip_report] if name not in known]:
        raise ValueError(f"unknown report: {', '.join(unknown)} (reports: {', '.join(known)})")
    if not args.all:
        if without := [name for name in args.report if guide_location(root / args.config, name) is None]:
            raise ValueError(f"no guide_location, so nowhere to publish: {', '.join(without)}")
        return list(dict.fromkeys(args.report))
    chosen = []
    for name in known:
        if name in args.skip_report:
            print(f"skipping {name}: --skip-report")
        elif guide_location(root / args.config, name) is None:
            print(f"skipping {name}: it has no guide_location")
        else:
            chosen.append(name)
    if not chosen:
        raise ValueError("there is no report to publish")
    return chosen


def resume_command(args: argparse.Namespace, done: list[str], left: list[str]) -> str:
    """The command that does the reports `left`, with the same options."""
    words = ["poetry", "run", "poe", "build-and-publish"]
    if args.all:
        words.append("--all")
        for name in dict.fromkeys([*args.skip_report, *done]):
            words += ["--skip-report", name]
    else:
        for name in left:
            words += ["--report", name]
    if args.config != "config/reports.toml":
        words += ["--config", args.config]
    words += [f"--{option.replace('_', '-')}" for option in
              ("skip_build", "no_compare_published", "no_push_data", "no_check_reproduce", "allow_extra_files",
               "keep", "yes") if getattr(args, option)]
    return shlex.join(words)


def build_and_publish(argv: list[str]) -> int:
    """Rebuild one report as a sealed run and publish it to its location, checking first what could fail afterwards."""
    parser = argparse.ArgumentParser(
        prog="build-and-publish",
        description="Delete a report's exports folder, run the report as a sealed run into it, then publish it to a "
                    "location. Every check is on unless turned off.")
    parser.add_argument("--to", help="The location to publish to, or a folder (default: the location that declares --report)")
    parser.add_argument("--report", action="append", default=[],
                        help="Report id; needed only when the location does not say which. Repeat to publish several, "
                             "each to its guide_location")
    parser.add_argument("--all", action="store_true", help="Every report with a guide_location, one at a time")
    parser.add_argument("--skip-report", action="append", default=[], help="With --all: leave this report out (repeatable)")
    common(parser, report=False)
    parser.add_argument("--skip-build", action="store_true", help="Publish what is already in the report's exports folder")
    parser.add_argument("--no-compare-published", action="store_true",
                        help="Do not compare with what the location holds now; publish without that question")
    parser.add_argument("--no-push-data", action="store_true",
                        help="Do not publish the input data; check that the published data holds the run's inputs")
    parser.add_argument("--no-check-reproduce", action="store_true", help="Do not pull the publication back and rerun it")
    parser.add_argument("--allow-extra-files", action="store_true",
                        help="Publish although the exports folder has files the run did not record (they are not sent)")
    parser.add_argument("--dir", help="Pull into this new folder for the rerun (kept only with --keep)")
    parser.add_argument("--keep", action="store_true", help="Keep the copy pulled for the rerun, and the rerun")
    parser.add_argument("--dry-run", action="store_true", help="Run the checks and print the steps, change nothing")
    parser.add_argument("--yes", action="store_true", help="Ask nothing, and publish even if nothing changed")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    several = args.all or len(args.report) > 1
    if args.all and args.report:
        return refuse("--all and --report cannot be combined; use --skip-report to leave reports out")
    if args.skip_report and not args.all:
        return refuse("--skip-report goes with --all")
    if several and (args.to or args.dir):
        return refuse("--to and --dir are for one report; several each go to their guide_location")
    try:
        if several:
            targets = [locate("push", name, guide_location(root / args.config, name), root, args.config)
                       for name in chosen_reports(args, root)]
        else:
            targets = [locate("push", args.report[0] if args.report else None, args.to, root, args.config)]
        warn_shared_data(root, args.config, [report for report, _, _ in targets])
    except (StorageError, ValueError, OSError) as error:
        return refuse(str(error))
    for report, where, location in targets:  # what can be checked for all of them, before the first is built
        if code := preflight(args, root, report, where, location):
            return code
    done: list[str] = []
    for number, (report, where, location) in enumerate(targets, 1):
        if several:
            print(f"\n=== {report} ({number} of {len(targets)}) to {where} ===", flush=True)
        try:
            code = publish_one(args, root, report, where, location)
        except KeyboardInterrupt:
            print("\nInterrupted.", file=sys.stderr)
            code = 130
        if code != 0:
            if several:
                left = [name for name, _, _ in targets[number - 1:]]
                print(f"Finished: {', '.join(done) or 'none'}. Not finished: {', '.join(left)}.\n"
                      f"To continue:\n    {resume_command(args, done, left)}", file=sys.stderr)
            return code
        done.append(report)
    return 0


def preflight(args: argparse.Namespace, root: Path, report: str, where: str, location: Location) -> int:
    """What can be known to fail before anything is built."""
    if location.url.startswith("gdrive:") and not google_ready():
        return refuse("Google Drive needs the optional packages and a saved sign-in: `poetry install --with storage`, "
                      "then `poe gdrive-login --write`.")
    try:  # the push would refuse this too, but only after the exports were deleted and rebuilt
        held = held_report(location, root, report)
    except (StorageError, ValueError, OSError) as error:
        return refuse(str(error))
    if held not in (None, report):
        return refuse(f"{where} holds a publication of the report {held!r}, not {report!r}")
    if not args.skip_build:
        if (state := git_state(root))["clean"] is not True:
            return refuse("the Git tree is not clean, so the run could not be published: "
                          + (", ".join(state["changed_files"][:6]) or state.get("note") or "unknown"))
        try:
            require_locked_environment(root)
        except RuntimeError as error:
            return refuse(str(error))
    if occupied(args.dir):
        return refuse(f"{args.dir} exists and is not empty; choose a new folder")
    return 0


def publish_one(args: argparse.Namespace, root: Path, report: str, where: str, location: Location) -> int:
    """Build one report and publish it to `location`."""
    paths = ["--project-root", str(root)]
    shared = [*paths, "--config", args.config, "--report", report]
    check = [*shared, "--from", where, *(["--dir", args.dir] if args.dir else []), *(["--keep"] if args.keep else [])]
    build = [] if args.skip_build else [
        ("clean-exports", cli.main, [*paths, "clean-exports", "--config", args.config, "--report", report]),
        ("execute", cli.main, [*paths, "execute", "--config", args.config, "--report", report])]
    plan = {"publish": True}  # compare-published turns this off
    push = [*shared, "push", "--to", where, *([] if args.allow_extra_files else ["--strict"])]
    steps: list[tuple[str, Callable[[], int]]] = [(name, partial(step, arguments)) for name, step, arguments in build]
    steps.append(("check-exports", partial(check_exports, root, args.config, report, allow_extra=args.allow_extra_files)))
    if not args.no_compare_published:
        steps.append(("compare-published",
                      partial(compare_published, location, root, args.config, report, plan, yes=args.yes)))
    publishing = set()
    if not location.data:
        print(f"note: {where} names no data location, so no input data is published or checked")
    elif args.no_push_data:
        publishing.add("check-data")
        steps.append(("check-data", partial(check_data, location, root, args.config, report, yes=args.yes)))
    else:  # before the report, so the publication never names data that lacks the run's inputs
        publishing.add("data push")
        data = [*shared, "push", "--to", location.data, *(["--yes"] if args.yes else [])]
        steps.append(("data push", partial(DATA.main, data)))
    publishing.add("publications push")
    steps += [("publications push", partial(PUBLICATIONS.main, push)),
              # a file changed after the push shows now
              ("publications verify", partial(PUBLICATIONS.main, [*shared, "verify", "--at", where]))]
    if not args.no_check_reproduce:
        steps.append(("reproduce-published", partial(reproduce_published, check)))
    for name, step_ in steps:
        if args.dry_run:
            print(f"would run: {name} (report {report}, location {where})")
            continue
        if name in publishing and not plan["publish"]:
            continue
        print(f"running: {name}", flush=True)
        if (code := step_()) != 0:
            pushed = (" (the publication is already on the location; `poe publications rollback` can restore the "
                      "earlier one)" if plan["publish"] else " (nothing was pushed)")
            hint = {"reproduce-published": pushed,
                    "publications verify": " (the files on the location do not match its publication; "
                                           "the output above says which)"}
            print(f"error: build-and-publish stopped at {name}" + hint.get(name, ""), file=sys.stderr)
            return code
    return 0


def reproduce_published(argv: list[str]) -> int:
    """Pull a publication back and rerun its report from this checkout, and compare.

    The pulled copy goes in a new temporary folder, or in exactly `--dir` (its data beside it, as `<dir>-data`).
    Nothing is deleted if the rerun differs or anything fails; with an identical result the pulled copy, the data
    and the rerun are deleted unless `--keep` was given.
    """
    parser = argparse.ArgumentParser(
        prog="reproduce-published",
        description="Pull a publication, rerun its report from this checkout and compare. This checkout is never moved; "
                    "from a commit other than the one that made the publication it still runs, with a note saying so.")
    parser.add_argument("--from", dest="source", required=True, help="The location to pull from, or a folder")
    common(parser)
    parser.add_argument("--dir", help="Pull into this new or empty folder, not a temporary one; deleted unless --keep")
    parser.add_argument("--keep", action="store_true", help="Keep the pulled copy and the rerun, and print where they are")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    try:
        report, where, _ = locate("pull", args.report, args.source, root, args.config)
    except StorageError as error:
        return refuse(str(error))
    if occupied(args.dir):
        return refuse(f"{args.dir} exists and is not empty; choose a new folder")
    data_dir = Path(args.dir).resolve().with_name(Path(args.dir).resolve().name + "-data") if args.dir else None
    if data_dir and data_dir.exists():
        return refuse(f"{data_dir} exists; choose another folder or remove it")
    pulled = Path(args.dir).resolve() if args.dir else Path(tempfile.mkdtemp(prefix="reproduce-published-")).resolve()

    def finish(code: int) -> int:
        if code == 0 and not args.keep:
            shutil.rmtree(pulled, ignore_errors=True)
        else:
            print(f"Kept: the pulled copy {pulled}", file=sys.stderr if code else sys.stdout)
        return code

    code = PUBLICATIONS.main(["--project-root", str(root), "--config", args.config, "--report", report,
                                  "pull", "--from", where, "--to", str(pulled)])
    if code != 0:
        return finish(code)
    published = json.loads((pulled / "manifest.json").read_text()).get("git", {}).get("commit")
    here = git_state(root)
    force = here["commit"] != published or here["clean"] is not True
    if force:  # the rerun is still worth running: it shows whether this code still reproduces the publication
        changed = ", ".join(here["changed_files"][:6])
        print(f"note: the publication was made at commit {str(published)[:8]}; this checkout is at "
              f"{str(here['commit'])[:8]}" + ("" if here["clean"] else f" and has uncommitted changes ({changed or 'unknown'})")
              + ". The rerun uses this checkout's code, so a difference may come from changes since. To rerun the exact "
              f"code instead: `git switch --detach {str(published)[:8]}` (your branch is untouched; `git switch -` "
              "returns) and run this again. This checkout was not moved.", file=sys.stderr)
    if reproduce.data_pointer(pulled) is None:
        print("note: this publication does not say where its input data is published, so the rerun reads this "
              "checkout's data folder; that shows the code reproduces it, not that the publication stands on its own.",
              file=sys.stderr)
    try:
        code = reproduce.reproduce(pulled, project_root=root, force=force, keep=args.keep, data_to=data_dir,
                                   local_fallback=False)
    except compare.CompareError as error:
        print(f"error: {error}", file=sys.stderr)
        code = 2
    if code != 0:
        print("error: the rerun differs from the publication, or failed; see above", file=sys.stderr)
    return finish(code)


COMMANDS = {"build-and-publish": build_and_publish, "reproduce-published": reproduce_published}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in COMMANDS:
        print(f"usage: python -m notebook_project.publish_cli {{{','.join(COMMANDS)}}} [options]", file=sys.stderr)
        return 2
    if problem := unusable_tmpdir():
        return refuse(problem)
    return COMMANDS[args[0]](args[1:])


if __name__ == "__main__":
    raise SystemExit(main())
