"""The template's runner, compare, reproduce and publish commands, run with this project's snapshot adapter.

The copied modules build the template's `SnapshotAdapter` by name. This project's reports name their guide
files differently (`project_snapshot.ProjectSnapshotAdapter`), so for the duration of a command the name is
replaced, in each module that builds one, and put back afterwards (as `project_snapshot.main` does for
`snapshot`). The copied files are not edited for this.

    python -m deportation.project_cli execute --report analysis-macomb --output-root ../exports
    python -m deportation.project_cli clean-exports --report analysis-macomb
    python -m deportation.project_cli compare-exports BASELINE [CANDIDATE] [--review FILE]
    python -m deportation.project_cli reproduce run BASELINE [--review FILE] [--force]
    python -m deportation.project_cli reproduce checkout BASELINE
    python -m deportation.project_cli publications push|pull|list|verify|rollback|reserve ...
    python -m deportation.project_cli data push|pull ...

`execute` and `clean-exports` refuse to run without `--report`: the template defaults to a synthetic report that
this project does not have, and `clean-exports` would otherwise delete every report's folder.

Each location in `config/reports.local.toml` declares the one report it holds (`report = "<id>"`), because a location
keeps one report's publication and the template does not stop a push of one report into another's folder. A report may
have several locations (test, release, ...). A command that names a location (`--to`, `--from`, `--at`) needs no
`--report`: it is read from the location, and a `--report` that is given must agree. With no location, `--report` is
needed and the location is the one that declares it. A folder given as `--to ../somewhere` is a rehearsal and is
not checked.

    python -m deportation.project_cli build-and-publish --to oakland-test [--report analysis-cafe] [--skip-build] [--dry-run] [--check-reproduce]
    python -m deportation.project_cli reproduce-published --from oakland-test [--dir DIR] [--keep]

`build-and-publish` checks everything it can first, then runs `clean-exports`, `execute` and `publications push`, and
with `--check-reproduce` then `reproduce-published`. That pulls the publication back, reruns the report from this
checkout and compares; it never moves the checkout (a publication made at another commit is rerun anyway, with a note that names the commit).
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path

from . import cli, compare, reproduce, runner, snapshot_adapter
from .config import load_reports
from .git_provenance import git_state
from .project_snapshot import ProjectSnapshotAdapter
from .storage import cli as publications_cli
from .storage import data_cli, gdrive_google, locations

# Every module that builds a `SnapshotAdapter` by name: the three copied commands, and `snapshot_adapter` itself
# (`storage/data_cli.py` imports the name from there inside its `main`).
ADAPTER_MODULES = (runner, reproduce, compare, snapshot_adapter)


@contextlib.contextmanager
def project_adapter() -> Iterator[None]:
    """Make the copied commands build `ProjectSnapshotAdapter` until the block ends."""
    original = [getattr(module, "SnapshotAdapter") for module in ADAPTER_MODULES]
    for module in ADAPTER_MODULES:
        setattr(module, "SnapshotAdapter", ProjectSnapshotAdapter)
    try:
        yield
    finally:
        for module, adapter in zip(ADAPTER_MODULES, original):
            setattr(module, "SnapshotAdapter", adapter)


def option_value(argv: list[str], name: str) -> str | None:
    """The value given for `--name` (as `--name value` or `--name=value`), if any."""
    for index, argument in enumerate(argv):
        if argument == name:
            return argv[index + 1] if index + 1 < len(argv) else None
        if argument.startswith(name + "="):
            return argument.split("=", 1)[1]
    return None


def require_report(command: str, argv: list[str]) -> bool:
    """False, after saying so, when a command that needs `--report` was not given it (`--help` is let through)."""
    if "-h" in argv or "--help" in argv or option_value(argv, "--report"):
        return True
    root = Path(option_value(argv, "--project-root") or Path.cwd())
    try:
        known = ", ".join(report.id for report in load_reports(root.resolve(), option_value(argv, "--config") or "config/reports.toml"))
    except (OSError, ValueError, KeyError):
        known = "see config/reports.toml"
    print(f"error: {command} needs --report <id> ({known}).", file=sys.stderr)
    return False


LOCATION_OPTION = {"push": "--to", "reserve": "--to", "pull": "--from",
                   "list": "--at", "snapshots": "--at", "verify": "--at", "rollback": "--at"}


def declared_locations(argv: list[str]) -> dict[str, dict]:
    """The configured locations, by name (`config/reports.toml`, then `reports.local.toml` over it, key by key)."""
    root = Path(option_value(argv, "--project-root") or Path.cwd())
    config = root / (option_value(argv, "--config") or "config/reports.toml")
    declared: dict[str, dict] = {}
    for path in (config, locations.local_overrides(config)):
        if path.is_file():
            for name, table in (tomllib.loads(path.read_text()).get("locations") or {}).items():
                declared[name] = {**declared.get(name, {}), **table}
    return declared


def locate(argv: list[str]) -> tuple[list[str], str | None]:
    """The `publications` arguments with `--report` filled in from the location, or why the command must not run.

    A named location says which report it holds; a `--report` that is given must be that one. With no location the
    report is needed, and the location is the one that declares it. A choice that is not a configured name is a
    folder (a rehearsal) or an unknown name, which the template deals with; it needs `--report`.
    """
    subcommand = next((argument for argument in argv if argument in LOCATION_OPTION), None)
    if subcommand is None:
        return argv, None
    option, report, declared = LOCATION_OPTION[subcommand], option_value(argv, "--report"), declared_locations(argv)
    choice = option_value(argv, option)
    if choice in declared:
        held = declared[choice].get("report")
        if held is None:
            return argv, (f"location {choice!r} does not say which report it holds. Add `report = \"<id>\"` to "
                          f"[locations.{choice}] in config/reports.local.toml (a location holds one report's publication).")
        if report not in (None, held):
            return argv, f"location {choice!r} holds the report {held!r}, not {report!r}; refusing to {subcommand} it."
        return (argv if report else ["--report", held, *argv]), None
    if report is None:
        known = ", ".join(sorted({str(table["report"]) for table in declared.values() if table.get("report")}))
        return argv, f"{subcommand} needs a configured location (--{option[2:]}) or --report <id> ({known or 'see config/reports.toml'})."
    if choice is not None:
        return argv, None
    holders = [name for name, table in declared.items() if table.get("report") == report]
    if len(holders) == 1:
        return [*argv, option, holders[0]], None
    if holders:
        return argv, f"several locations declare the report {report!r} ({', '.join(holders)}); choose one with {option}."
    return argv, (f"no location declares the report {report!r}. Add a [locations.<name>] with url, mode and "
                  f"report = \"{report}\" to config/reports.local.toml.")


def google_ready() -> bool:
    """Whether the Google packages are installed and a sign-in has been saved (nothing is sent to Google)."""
    return importlib.util.find_spec("googleapiclient") is not None and gdrive_google.TOKEN_FILE.is_file()


def build_and_publish(argv: list[str]) -> int:
    """Rebuild one report as a sealed run and publish it to its location, checking first what could fail afterwards."""
    parser = argparse.ArgumentParser(
        prog="build-and-publish",
        description="Delete a report's exports folder, run the report as a sealed run into it, then publish it to a "
                    "location. Checks the location, the Git tree and the Google sign-in first.")
    parser.add_argument("--to", help="The location to publish to (it says which report to build), or a folder to rehearse into")
    parser.add_argument("--report", help="Report id; needed only with a folder, or with no --to when one location declares it")
    parser.add_argument("--skip-build", action="store_true", help="Publish what is already in the report's exports folder")
    parser.add_argument("--check-reproduce", action="store_true",
                        help="After the push, pull the publication back, rerun the report and compare (reproduce-published)")
    parser.add_argument("--dir", help="With --check-reproduce: pull into this new folder (kept only with --keep)")
    parser.add_argument("--keep", action="store_true", help="With --check-reproduce: keep the pulled copy and the rerun")
    parser.add_argument("--dry-run", action="store_true", help="Run the checks and print the steps, change nothing")
    parser.add_argument("--project-root", help="Project root (default: the current directory)")
    parser.add_argument("--config", help="Report config, relative to the project root (default: config/reports.toml)")
    args = parser.parse_args(argv)
    shared = [*(["--project-root", args.project_root] if args.project_root else []),
              *(["--config", args.config] if args.config else [])]
    root = Path(args.project_root or Path.cwd()).resolve()

    def refuse(message: str) -> int:
        print(f"error: {message}", file=sys.stderr)
        return 2

    reports = {report.id: report for report in load_reports(root, args.config or "config/reports.toml")}
    push, problem = locate([*shared, *(["--report", args.report] if args.report else []), "push",
                            *(["--to", args.to] if args.to else [])])
    if problem:
        return refuse(problem.replace("push needs", "build-and-publish needs"))
    report = option_value(push, "--report") or ""
    if report not in reports:
        return refuse(f"unknown report {report!r} (known: {', '.join(reports)})")
    where = option_value(push, "--to") or ""
    url = declared_locations(push).get(where, {}).get("url", "")
    if str(url).startswith("gdrive:") and not google_ready():
        return refuse("Google Drive needs the optional packages and a saved sign-in: `poetry install --with storage`, "
                      "then `poe gdrive-login --write`.")
    if not args.skip_build and (state := git_state(root))["clean"] is not True:
        return refuse("the Git tree is not clean, so the run could not be published: "
                      + (", ".join(state["changed_files"][:6]) or state.get("note") or "unknown"))
    if args.dir and Path(args.dir).exists() and (not Path(args.dir).is_dir() or any(Path(args.dir).iterdir())):
        return refuse(f"{args.dir} exists and is not empty; choose a new folder")
    build = [] if args.skip_build else [
        ["clean-exports", *shared, "--report", report],
        ["execute", *shared, "--report", report, "--output-root", reports[report].output_root]]
    steps = [*build, ["publications", *shared, "--report", report, "push", "--to", where]]
    if args.check_reproduce:
        steps.append(["reproduce-published", *shared, "--report", report, "--from", where,
                      *(["--dir", args.dir] if args.dir else []), *(["--keep"] if args.keep else [])])
    for step in steps:
        print(("would run: " if args.dry_run else "running: ") + "poe " + " ".join(step))
        if not args.dry_run and (code := main(step)) != 0:
            print(f"error: build-and-publish stopped at {step[0]}"
                  + (" (the publication is already on the location; `poe publications rollback` can restore the earlier one)"
                     if step[0] == "reproduce-published" else ""), file=sys.stderr)
            return code
    return 0


def reproduce_published(argv: list[str]) -> int:
    """Pull a publication back and rerun its report from this checkout, and compare.

    The pulled copy goes in a new folder made with `tempfile.mkdtemp`, or in exactly `--dir`. If the publication says where its input data is published, that
    data is pulled too, into a new folder beside the pulled copy, and the rerun reads it instead of this checkout's data folder; so an identical result shows that the
    publication stands on its own. A publication that does not say reads this checkout's data folder, with a note.

    Best from the commit that made the publication; from another it still runs (with a note saying what to do to rerun
    the exact code) and shows whether this code reproduces it. The checkout is never moved. Nothing is deleted if
    the rerun differs or anything fails, so it can be looked at; with an identical result the pulled copy and the
    rerun are deleted unless `--keep` was given.
    """
    parser = argparse.ArgumentParser(
        prog="reproduce-published",
        description="Pull a publication, rerun its report from this checkout and compare. This checkout is never moved; "
                    "from a commit other than the one that made the publication it still runs, with a note saying so.")
    parser.add_argument("--from", dest="source", required=True, help="The location to pull from (it says which report), or a folder")
    parser.add_argument("--report", help="Report id; needed only with a folder")
    parser.add_argument("--dir", help="Pull into this new or empty folder (the data goes beside it as <folder>-data), not a temporary one; deleted unless --keep")
    parser.add_argument("--keep", action="store_true", help="Keep the pulled copy and the rerun, and print where they are")
    parser.add_argument("--project-root", help="Project root (default: the current directory)")
    parser.add_argument("--config", help="Report config, relative to the project root (default: config/reports.toml)")
    args = parser.parse_args(argv)
    shared = [*(["--project-root", args.project_root] if args.project_root else []),
              *(["--config", args.config] if args.config else [])]
    root = Path(args.project_root or Path.cwd()).resolve()
    pull, problem = locate([*shared, *(["--report", args.report] if args.report else []), "pull", "--from", args.source])
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 2
    report = option_value(pull, "--report") or ""
    if args.dir and Path(args.dir).exists() and (not Path(args.dir).is_dir() or any(Path(args.dir).iterdir())):
        print(f"error: {args.dir} exists and is not empty; choose a new folder", file=sys.stderr)
        return 2
    wanted = os.environ.get("TMPDIR")
    if not args.dir and wanted and Path(tempfile.gettempdir()).resolve() != Path(wanted).resolve():
        print(f"error: TMPDIR={wanted} cannot be used (is it mounted and writable?); fix it or give --dir", file=sys.stderr)
        return 2
    pulled = Path(args.dir).resolve() if args.dir else Path(tempfile.mkdtemp(prefix="reproduce-published-")).resolve()
    reruns = root / "exports" / "reproduced"
    before = set(reruns.iterdir()) if reruns.is_dir() else set()
    keep = args.keep
    data_dir = pulled.with_name(pulled.name + "-data")  # used only if the publication says where its data is
    if data_dir.exists():
        print(f"error: {data_dir} exists; choose another folder or remove it", file=sys.stderr)
        return 2

    def finish(code: int) -> int:
        made = (set(reruns.iterdir()) if reruns.is_dir() else set()) - before
        data = [data_dir] if data_dir.exists() else []
        if code == 0 and not keep:
            for folder in [pulled, *data, *made]:
                shutil.rmtree(folder, ignore_errors=True)
            return 0
        print(f"Kept: the pulled copy {pulled}" + "".join(f"; the pulled data {folder}" for folder in data)
              + "".join(f"; the rerun {folder}" for folder in sorted(made)), file=sys.stderr if code else sys.stdout)
        return code

    code = main(["publications", *shared, "--report", report, "pull", "--from", args.source, "--to", str(pulled)])
    if code != 0:
        return finish(code)
    published = json.loads((pulled / "manifest.json").read_text()).get("git", {}).get("commit")
    here = git_state(root)
    force: list[str] = []
    if here["commit"] != published or here["clean"] is not True:
        force = ["--force"]  # the rerun is still worth running: it shows whether this code still reproduces the publication
        changed = ", ".join(here["changed_files"][:6])
        print(f"note: the publication was made at commit {str(published)[:8]}; this checkout is at "
              f"{str(here['commit'])[:8]}" + ("" if here["clean"] else f" and has uncommitted changes ({changed or 'unknown'})")
              + ". The rerun uses this checkout's code, so a difference may come from changes since. To rerun the exact code "
              f"instead: `git switch --detach {str(published)[:8]}` (your branch is untouched; `git switch -` returns) and run "
              "this again. This checkout was not moved.", file=sys.stderr)
    pointer = (json.loads((pulled / "publication.json").read_text()) if (pulled / "publication.json").is_file() else {}).get("data")
    if pointer:
        code = main(["data", *shared, "--report", report, "pull", "--from", pointer["url"], "--for-publication", str(pulled),
                     "--to", str(data_dir)])
        if code != 0:
            return finish(code)
        code = rerun_on_pulled_data(pulled, data_dir, root, force=bool(force))
    else:
        print("note: this publication does not say where its input data is published, so the rerun reads this checkout's "
              "data folder; that shows the code reproduces it, not that the publication stands on its own.", file=sys.stderr)
        code = main(["reproduce", "run", str(pulled), *force])
    if code != 0:
        print("error: the rerun differs from the publication, or failed; see above", file=sys.stderr)
    return finish(code)


def rerun_on_pulled_data(pulled: Path, data_dir: Path, root: Path, *, force: bool) -> int:
    """`reproduce run`, reading the inputs from `data_dir` (the data the publication points to) and not from the checkout."""
    try:
        manifest = compare.sealed_manifest(pulled.resolve())
        adapter = reproduce.SnapshotAdapter(root, manifest["report_config"], manifest["report_id"], read_defaults=False)
        adapter.configure_input_dir(data_dir)
        return reproduce.reproduce(pulled, project_root=root, force=force, adapter=adapter,
                                   run=lambda directory, **options: runner.execute(directory, input_root=data_dir, **options))
    except compare.CompareError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


def run_template_cli(argv: list[str]) -> int:
    """The template's `cli.main`, which reads `sys.argv`."""
    command, rest = argv[0], argv[1:]
    given = [index for index, argument in enumerate(rest) if argument == "--project-root" or argument.startswith("--project-root=")]
    if given:  # the template's command takes it before the subcommand; accept it after, like the others
        index = given[0]
        width = 1 if "=" in rest[index] or index + 1 >= len(rest) else 2
        argv = [*rest[index:index + width], command, *rest[:index], *rest[index + width:]]
    saved = sys.argv
    sys.argv = ["deportation", *argv]
    try:
        return cli.main()
    finally:
        sys.argv = saved


COMMANDS: dict[str, Callable[[list[str]], int]] = {
    "execute": run_template_cli,
    "clean-exports": run_template_cli,
    "compare-exports": compare.main,
    "reproduce": reproduce.main,
    "publications": publications_cli.main,
    "data": data_cli.main,
    "build-and-publish": build_and_publish,
    "reproduce-published": reproduce_published,
}
NEEDS_REPORT = {"execute", "clean-exports"}


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] not in COMMANDS:
        print(f"usage: python -m deportation.project_cli {{{','.join(COMMANDS)}}} [options] (add --help to a command)",
              file=sys.stderr)
        return 2
    command, rest = args[0], args[1:]
    if command in NEEDS_REPORT and not require_report(command, rest):
        return 2
    if command == "publications" and not {"-h", "--help"} & set(rest) and any(a in LOCATION_OPTION for a in rest):
        rest, problem = locate(rest)
        if problem:
            print(f"error: {problem}", file=sys.stderr)
            return 2
    with project_adapter():
        # `execute` and `clean-exports` are subcommands of the template's one command
        return COMMANDS[command]([command, *rest] if command in NEEDS_REPORT else rest)


if __name__ == "__main__":
    raise SystemExit(main())
