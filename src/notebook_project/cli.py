"""Small CLI behind Poe tasks; paths resolve relative to --project-root."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from . import labels
from .config import load_report, load_reports
from civic_notebook_tools.project.ignore_patterns import matches_ignore_patterns
from civic_notebook_tools.storage.base import StorageError
from civic_notebook_tools.storage.guide import PARAMETER
from civic_notebook_tools.snapshot.temporary import unusable_tmpdir
from .runner import clean_exports, commit_summary, execute, materialize

# Ruff and Mypy report problems, as configured in pyproject.toml. Pylance keeps completion and hover only.
VSCODE_SETTINGS = {
    "python.analysis.ignore": ["*"],
    "ruff.importStrategy": "fromEnvironment",
    "mypy-type-checker.importStrategy": "fromEnvironment",
}
VSCODE_EXTENSIONS = ("ms-python.python", "ms-toolsai.jupyter", "caenrigen.jupytext-sync", "charliermarsh.ruff", "ms-python.mypy-type-checker")


def vscode(root: Path) -> None:
    """Add this project's settings to .vscode/settings.json, keeping any others."""
    path = root / ".vscode" / "settings.json"
    settings = {}
    if path.exists():
        try:
            settings = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as error:
            raise SystemExit(
                f"{path} is not plain JSON ({error}); it is unchanged. "
                "Remove its comments and trailing commas, then run this again."
            )
    # The environment running this task is the one VS Code should use, wherever Poetry created it.
    settings = {**settings, **VSCODE_SETTINGS, "python.defaultInterpreterPath": sys.executable}
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {path}")
    print("Install the VS Code extensions: " + ", ".join(VSCODE_EXTENSIONS))
    print(f"Then run 'Python: Select Interpreter' ({sys.executable}) and 'Developer: Reload Window'.")


def hygiene(root: Path) -> None:
    paths = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).decode().split("\0")
    forbidden = {"data", "exports", ".runs", ".notebook-baselines", ".snapshots", ".venv"}
    bad = [p for p in paths if p and (Path(p).parts[0] in forbidden or p.endswith(".ipynb") or Path(p).name.startswith(".env"))]
    if bad:
        raise ValueError(f"Generated/private paths are tracked: {bad}")


VERSIONED_PACKAGES = ("papermill", "jupytext", "nbformat", "nbconvert", "ipykernel", "ipython", "matplotlib", "pandas", "pillow")
VERSIONED_TOOLS = (("pandoc", "--version"), ("poetry", "--version"), ("git", "--version"))


def versions() -> dict[str, str]:
    """The tool and package versions a run depends on, for bug reports and validation records."""
    import importlib.metadata
    found = {"python": sys.version.split()[0]}
    for package in VERSIONED_PACKAGES:
        try:
            found[package] = importlib.metadata.version(package)
        except importlib.metadata.PackageNotFoundError:
            found[package] = "not installed"
    for tool, flag in VERSIONED_TOOLS:
        try:
            found[tool] = subprocess.run([tool, flag], capture_output=True, text=True, check=True).stdout.splitlines()[0]
        except (OSError, subprocess.CalledProcessError, IndexError):
            found[tool] = "not available"
    return found


EXAMPLE_REPORT = "synthetic-voting"


def report_sources(root: Path, config: str, report: str | None) -> list[Path]:
    """The notebook sources of one report, or of every report (a notebook two reports share is listed once)."""
    reports = [load_report(root, config, report)] if report else load_reports(root, config)
    return list(dict.fromkeys(root / entry.source for entry in reports))


def materialize_notebooks(root: Path, config: str, report: str | None, destination: Path | None) -> None:
    """Create working copies. Asked for one report, an existing copy is an error; asked for all, it is kept."""
    if destination is not None and report is None and len(report_sources(root, config, None)) > 1:
        raise ValueError("--destination names one notebook: add --report")
    for source in report_sources(root, config, report):
        target = root / destination if destination else source.with_suffix(".ipynb")
        if report is None and target.exists():
            print(f"Kept {target}")
            continue
        materialize(source, target)
        print(target)


def sync_notebooks(root: Path, config: str, report: str | None) -> None:
    for source in report_sources(root, config, report):
        subprocess.run([sys.executable, "-m", "jupytext", "--sync", str(source)], cwd=root, check=True)


def open_notebooks(root: Path, config: str, report: str | None, extra: list[str]) -> None:
    """Open the working copies in JupyterLab, creating any that are missing."""
    notebooks = []
    for source in report_sources(root, config, report):
        target = source.with_suffix(".ipynb")
        if not target.exists():
            materialize(source, target)
        notebooks.append(str(target))
    subprocess.run([sys.executable, "-m", "jupyter", "lab", *notebooks, *extra], cwd=root, check=True)


def smoke(root: Path) -> Path:
    # Outputs go to a throwaway directory so a check does not touch your real exports. No publication is looked up
    # (the guide's address is given as empty), so a developer's config/reports.local.toml cannot change the check.
    with tempfile.TemporaryDirectory(prefix="notebook-smoke-") as scratch:
        for report in load_reports(root):
            run = execute(root, report_id=report.id, output_root=Path(scratch), parameters={PARAMETER: ""})
            check_complete(run)
            if report.id == EXAMPLE_REPORT:
                _smoke(root, run)
        return run


def check_complete(run: Path) -> None:
    manifest = json.loads((run / "manifest.json").read_text())
    if manifest["status"] != "complete" or sorted(manifest["artifacts"]) != sorted(
            str(path.relative_to(run)) for path in run.rglob("*")
            if path.is_file() and path.name != "manifest.json" and not matches_ignore_patterns(path)):
        raise AssertionError("A fresh run must be complete and list exactly the files it wrote")


def _smoke(root: Path, run: Path) -> Path:
    """Check the example report against what is known about its synthetic inputs."""
    import csv
    with (run / "tables" / "election_summary.tsv").open() as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    if [(row["Participants"], row["Roster members"]) for row in rows] != [("45", "60"), ("40", "60")]:
        raise AssertionError("Synthetic totals differ from independent fixture expectations")
    markdown = (run / "synthetic-voting.md").read_text()
    if "INTERNAL_DIAGNOSTIC" in markdown or "{roster_size" in markdown or "{focus_" in markdown:
        raise AssertionError("Internal output or unresolved template leaked into report")
    # The summary is calculated late but must sit before the first section that follows the introduction.
    if not 0 <= markdown.find("**Summary.**") < markdown.find("The frozen roster contains"):
        raise AssertionError("The deferred summary must appear in its slot, before the overview")
    guide = (run / "synthetic-voting-data-and-methods.md").read_text()
    if "## Input tables and validation" in markdown or "## Precinct calculations and Table 2" in markdown:
        raise AssertionError("Guide details leaked into main report")
    generated = ("Table `election_summary`:", "Artifact: `tables/precinct_summary.tsv`.", "* **`Participation (%)`**", "Unit: percent (0-100), one decimal.")
    if any(text not in guide for text in generated) or "The roster has 60 rows" not in guide or "numerators sum to 40" not in guide or "{roster_size" in guide:
        raise AssertionError("Guide calculations missing or unresolved")
    if (run / "snapshot").exists():
        raise AssertionError("Inputs and source are not copied into the run")
    return run


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd(), help="Explicit project root; defaults to invocation directory")
    commands = parser.add_subparsers(dest="command", required=True)
    summaries = {
        "execute": "Run every report (or one with --report) in a fresh kernel, into <output_root>/<report>/",
        "clean-exports": "Delete the output directories of the configured reports (all, or one with --report)",
        "materialize": "Create each notebook's local .ipynb working copy from its tracked source (never overwrites)",
        "sync": "Sync each notebook's .py source and .ipynb working copy (Jupytext)",
        "notebook": "Open the notebooks in JupyterLab, creating any working copy that is missing",
        "smoke": "Run every report end to end and check its outputs",
        "hygiene": "Check that generated or private files are not tracked by Git",
        "versions": "Print the Python, package and tool versions a run depends on",
        "vscode": "Set up VS Code for this checkout (.vscode/settings.json)",
    }
    for command, summary in summaries.items():
        sub = commands.add_parser(command, help=summary, description=summary)
        if command in {"execute", "materialize", "sync", "notebook", "clean-exports"}:
            sub.add_argument("--config", default="config/reports.toml")
        if command in {"execute", "materialize", "sync", "notebook", "clean-exports"}:
            sub.add_argument("--report", help="Only this report (default: every configured report)")
        if command == "execute":
            sub.add_argument("--input-root", type=Path)
            sub.add_argument("--output-root", type=Path, help="Where report directories go (default: the report's output_root, exports)")
            sub.add_argument("--no-git", action="store_true", help="Do not record Git provenance (for a broken Git)")
            sub.add_argument("--no-lock-check", action="store_true", help="Run even if the installed packages differ from poetry.lock")
            sub.add_argument("--parameters", default="{}", help="JSON object of declared non-secret report parameters")
            sub.add_argument("--timeout", type=int, default=120)
        if command == "materialize":
            sub.add_argument("--destination", type=Path, help="Default: beside the report's source, as .ipynb")
    args, extra = parser.parse_known_args(argv)
    if extra and args.command != "notebook":  # only JupyterLab takes further arguments
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    root = args.project_root.resolve()
    if problem := unusable_tmpdir():
        print(f"error: {problem}", file=sys.stderr)
        return 2
    try:
        if args.command == "hygiene":
            hygiene(root)
        elif args.command == "versions":
            print("\n".join(f"{name}: {value}" for name, value in versions().items()))
        elif args.command == "vscode":
            vscode(root)
        elif args.command == "smoke":
            print(smoke(root))
        elif args.command == "materialize":
            materialize_notebooks(root, args.config, args.report, args.destination)
        elif args.command == "sync":
            sync_notebooks(root, args.config, args.report)
        elif args.command == "notebook":
            open_notebooks(root, args.config, args.report, extra)
        elif args.command == "execute":
            reports = [args.report] if args.report else [entry.id for entry in load_reports(root, args.config)]
            for report_id in reports:  # the first failure stops the rest
                exports = execute(root, config=args.config, report_id=report_id, input_root=args.input_root,
                                  output_root=args.output_root, parameters=json.loads(args.parameters),
                                  timeout=args.timeout, skip_git=args.no_git, check_lock=not args.no_lock_check)
                print("\nRun successful")
                labels.show(("Commit", commit_summary(exports)), ("Exports", exports))
        elif args.command == "clean-exports":
            removed = clean_exports(root, config=args.config, report_id=args.report)
            print("\n".join(f"Removed {path}" for path in removed) or "Nothing to remove.")
    except StorageError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
