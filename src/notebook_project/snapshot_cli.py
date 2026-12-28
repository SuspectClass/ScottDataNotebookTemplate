"""snapshot: capture, review and explicitly accept reproducible report snapshots."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import webbrowser

from .snapshot_adapter import SnapshotAdapter
from .snapshot_base import describe_input_changes
from .temporary import unusable_tmpdir


# Long help text lives here: `snapshot help [command]` is the command reference.
SUMMARIES = {
    "capture": "Run every report and save a new snapshot; update latest.",
    "verify": "Verify a snapshot (default: latest).",
    "compare": "Compare accepted → latest by default; always write JSON and HTML.",
    "accept": "Accept a reviewed snapshot (default: latest).",
    "repeat": "Capture, update latest, compare against accepted; never accept automatically.",
    "cleanup": "Preview retention cleanup; --apply deletes eligible snapshots.",
    "help": "Show help, optionally for one command.",
}
DETAILS = {
    "capture": """\
PATH is a new destination; by default a timestamped directory under the snapshot directory (.snapshots/).
Destinations must not exist and must be outside every input root (a destination inside
the project is allowed when the input root is a strict ancestor of the project). `latest` moves
only after a complete, verified capture; a failed capture keeps its workspace for
diagnosis and moves nothing. --report runs one report. Without it, every report in
config/reports.toml runs.
The manifest records the Git commit the capture started from, whether the tree was
clean, and the names of any changed files (a warning is printed if it was not). With
no Git, or --no-git, that is recorded as unavailable; if Git is present but fails,
the capture stops with Git's message, and --no-git skips it. Files are not
re-checked afterwards: the manifest describes the state at the start, and does not
prove that nothing changed while the notebooks ran.""",
    "verify": """\
Checks the saved config and lockfile, notebook and artifact hashes, expected
report coverage, parameters, notebook errors and the files each run wrote. PATH
defaults to `latest`. If the input files on disk no longer match the recorded hashes,
a boxed "INPUT FILES DIFFER" warning is printed to stderr (verification itself still
succeeds). `repeat` and `compare` print the same warning, and the HTML review shows
it at the top, when baseline and candidate used different inputs.""",
    "compare": """\
With no paths, compares `accepted` → `latest`; with two, compares those captures
(one path is an error). Always writes JSON and an offline HTML review, and prints
the HTML path; --output chooses where. If the candidate is also the accepted
capture, the review goes under the snapshot directory's reviews/ so accepted evidence is not
changed. Packages (DOCX, PPTX, XLSX, any ZIP) compare member by member, ignoring
only the timestamps in docProps/core.xml; those show as CLOSE ENOUGH, not changes.
Runtime/input/source provenance differences are reported separately from outputs.""",
    "accept": """\
Moves `accepted` to PATH (default `latest`) after verifying it; never executes
anything. PATH must be inside the snapshot directory. Each acceptance is appended to
acceptance.jsonl there (time, capture, manifest hash).""",
    "repeat": """\
Captures again (same --report selection as capture), updates `latest`, and
compares with `accepted`, or with --baseline. Verifies the accepted evidence before
executing. Never accepts. Exit status follows compare.""",
    "cleanup": """\
Automatic cleanup: set `enabled = true` (and optionally `keep_newest = N`, default 5)
under [snapshot.cleanup] in config/reports.toml to run this after every successful
capture or repeat; --cleanup/--no-cleanup and --keep-newest N override it for one
run. It deletes without --apply, never removes the new capture, the --baseline or a
PATH you named, and the output lists what was removed and why the rest was kept.
It is off unless enabled.

Previews by default; --apply deletes eligible captures after planning and
validation. Keeps the newest --keep-newest captures plus the `latest` and `accepted`
targets; failed workspaces are retained.""",
}
EPILOG = """\
`latest` and `accepted` are visible links in the snapshot directory (.snapshots/ unless
[snapshot] directory in config/reports.toml says otherwise); the literal names also
work as path arguments. Other paths are relative to the project root.
The kernel is --kernel-name, else $SNAPSHOT_KERNEL, else the project's snapshot
kernel. Reports are registered once in config/reports.toml; comparison
policy (png = pixels|bytes, tsv = ordered|unordered|bytes) is its [snapshot] table.
Exit codes: 0 equal outputs/success, 1 changed outputs, membership or policy,
2 invalid evidence or input, or execution failure.
Operations hold .operation-lock in the snapshot directory; if a process died, inspect before
removing it by hand. Snapshots are immutable by convention: back them up."""


def parser_and_commands():
    parser = argparse.ArgumentParser(prog="snapshot", description=__doc__, epilog=EPILOG,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--project-root", type=Path, default=Path.cwd())
    parser.add_argument("--config", default="config/reports.toml")
    parser.add_argument("--kernel-name", help="Jupyter kernel (default: $SNAPSHOT_KERNEL, else the snapshot kernel)")
    commands = parser.add_subparsers(dest="command")
    parsers = {}
    for name, summary in SUMMARIES.items():
        description = summary + ("\n\n" + DETAILS[name] if name in DETAILS else "")
        sub = commands.add_parser(name, help=summary, description=description,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
        parsers[name] = sub
        if name in {"capture", "repeat", "verify", "accept"}:
            sub.add_argument("path", nargs="?", type=Path)
        if name in {"capture", "repeat"}:
            sub.add_argument("--report", help="Only this report")
            sub.add_argument("--no-git", action="store_true",
                             help="Do not record Git provenance (for a broken Git); input hashes are still recorded")
        if name == "repeat":
            sub.add_argument("--baseline", type=Path, help="Compare against this snapshot instead of accepted")
        if name == "compare":
            sub.add_argument("--report", help="Compare only this report")
            sub.add_argument("paths", nargs="*", type=Path, metavar="BASELINE CANDIDATE")
        if name == "compare":
            sub.add_argument("--output", type=Path, help="Write the HTML review here instead of beside the candidate")
        if name in {"compare", "repeat"}:
            sub.add_argument("--open", action="store_true", help="Open the generated HTML review in your browser")
        if name in {"capture", "repeat"}:
            sub.add_argument("--cleanup", action=argparse.BooleanOptionalAction, default=None,
                             help="Delete older captures after a successful capture "
                                  "(default: [snapshot.cleanup] enabled, else off)")
        if name in {"capture", "repeat", "cleanup"}:
            sub.add_argument("--keep-newest", "--keep", type=int, dest="keep_newest", metavar="N",
                             help="Newest captures to keep (default: [snapshot.cleanup] keep_newest, else 5)")
        if name == "cleanup":
            group = sub.add_mutually_exclusive_group()
            group.add_argument("--apply", action="store_true")
            group.add_argument("--dry-run", action="store_true", help="Default: preview only")
        if name == "help":
            sub.add_argument("topic", nargs="?")
    return parser, parsers


def main(argv=None):
    parser, commands = parser_and_commands()
    args = parser.parse_args(argv)
    if problem := unusable_tmpdir():
        print(f"error: {problem}", file=sys.stderr)
        return 2
    if args.command in {None, "help"}:
        topic = getattr(args, "topic", None)
        if topic and topic not in commands:
            parser.error(f"Unknown command: {topic}")
        (commands[topic] if topic else parser).print_help()
        return 0
    if args.command == "compare" and len(args.paths) not in {0, 2}:
        commands["compare"].error("Supply either no paths or BASELINE CANDIDATE")
    try:
        root = args.project_root.resolve()
        adapter = SnapshotAdapter(root, args.config, getattr(args, "report", None))
        adapter.skip_git = getattr(args, "no_git", False)
        storage = adapter.baseline_root
        def resolve(path, alias):
            selected = storage / str(path) if path is not None and str(path) in {"latest", "accepted"} else root / path if path is not None else storage / alias
            if not selected.exists():
                raise FileNotFoundError(f"Snapshot not found: {selected}. Capture first; accept a reviewed snapshot before comparing.")
            return selected.resolve()
        if args.command == "verify":
            result = adapter.verify(resolve(args.path, "latest"))
        elif args.command == "compare":
            left = resolve(args.paths[0], "accepted") if args.paths else resolve(None, "accepted")
            right = resolve(args.paths[1], "latest") if args.paths else resolve(None, "latest")
            result = compare_and_review(adapter, left, right, args.output, only=args.report)
        else:
            with adapter.operation():
                if args.command == "accept":
                    result = adapter.accept(resolve(args.path, "latest"))
                elif args.command == "cleanup":
                    keep = args.keep_newest if args.keep_newest is not None else adapter.cleanup_keep
                    result = adapter.cleanup(dry_run=not args.apply, keep=keep)
                else:
                    cleanup = adapter.cleanup_enabled if args.cleanup is None else args.cleanup
                    if args.keep_newest is not None and not cleanup:
                        raise ValueError("--keep-newest needs cleanup turned on: pass --cleanup or enable it in [snapshot.cleanup]")
                    baseline = resolve(args.baseline, "accepted") if args.command == "repeat" else None
                    if baseline is not None:
                        adapter.verify(baseline)  # Fail before execution if accepted evidence is invalid.
                    destination = root / args.path if args.path else storage / (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:8])
                    for report in adapter.reports:
                        inputs = (root / report.input_root).resolve()
                        # A project inside its input root (the input root is a strict ancestor) may keep
                        # snapshots in its own folders; a project that is its input root may not.
                        inside_project = inputs != root.resolve() and root.resolve().is_relative_to(inputs) and destination.resolve().is_relative_to(root.resolve())
                        if (destination.resolve() == inputs or destination.resolve().is_relative_to(inputs)) and not inside_project:
                            raise ValueError("Snapshot destination must be outside every input root")
                    kernel = args.kernel_name or os.environ.get(adapter.kernel_env_var) or adapter.default_kernel_name
                    adapter.capture(destination, kernel)
                    adapter._set_link("latest", destination)
                    if baseline is None:
                        result = {"snapshot": str(destination.resolve()), "latest": str(storage / "latest")}
                    else:
                        result = compare_and_review(adapter, baseline, destination, only=args.report)
                    if cleanup:
                        keep = args.keep_newest if args.keep_newest is not None else adapter.cleanup_keep
                        # Only after a complete capture; anything named on the command
                        # line (the destination and --baseline) is never removed.
                        named = tuple(p for p in (destination, baseline) if p is not None)
                        try:
                            result["cleanup"] = adapter.cleanup(dry_run=False, keep=keep, protect=named)
                        except (OSError, ValueError, RuntimeError, KeyError) as error:
                            result["cleanup"] = {"error": f"{type(error).__name__}: {error}", "removed": []}
        print(json.dumps(result, indent=2))
        warning = input_warning(args.command, result)
        if warning:
            print(warning, file=sys.stderr)
        if result.get("cleanup", {}).get("error"):
            print("Cleanup failed; nothing was deleted. The capture itself completed.", file=sys.stderr)
            return 2
        if getattr(args, "open", False) and result.get("html"):
            webbrowser.open_new_tab(Path(result["html"]["html"]).as_uri())
        return 0 if result.get("equal", True) else 1
    except (OSError, ValueError, RuntimeError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2


def input_warning(command, result):
    """A loud message when input files differ, since that explains many other failures."""
    if command == "verify":
        current = result.get("inputs_current", {})
        names = [*current.get("changed", []), *current.get("missing", [])]
        if current.get("matches", True):
            return None
        lines = [f"{name} ({'missing' if name in current['missing'] else 'changed'})" for name in names]
        what = ("The input files on disk are NOT the ones this snapshot was captured from:", lines,
                "The snapshot itself verified fine. Re-running it, or comparing a new capture with it,\n"
                "will differ because of this data, not because of code.")
    else:
        pair = result.get("provenance", {}).get("inputs")
        if not pair:
            return None
        lines = describe_input_changes(pair["baseline"], pair["candidate"])
        what = ("The baseline and the candidate were captured from DIFFERENT input files:", lines,
                "Differences in outputs below may come from this data change, not from code.")
    bar = "!" * 78
    return "\n".join([bar, "!! INPUT FILES DIFFER", bar, what[0], *("  - " + line for line in what[1]), "", what[2], bar])


def compare_and_review(adapter, baseline, candidate, output=None, only=None):
    result = adapter.compare(baseline, candidate, only=only)
    accepted = adapter.baseline_root / "accepted"
    protected = accepted.resolve() if accepted.exists() else None
    if baseline.resolve() == candidate.resolve() or candidate.resolve() == protected:
        directory = adapter.baseline_root / "reviews" / uuid.uuid4().hex[:12]
        directory.mkdir(parents=True)
    else:
        directory = candidate
    output = Path.cwd() / output if output is not None and not output.is_absolute() else output
    output = output or directory / "review.html"
    result["html"] = adapter.html_report(baseline, candidate, output, result=result)
    (directory / "comparison.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
