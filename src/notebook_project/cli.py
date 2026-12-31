"""Small CLI behind Poe tasks; paths resolve relative to --project-root."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from .config import load_report, load_reports
from civic_notebook_tools.snapshot.temporary import unusable_tmpdir
from .runner import materialize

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, default=Path.cwd(), help="Explicit project root; defaults to invocation directory")
    commands = parser.add_subparsers(dest="command", required=True)
    summaries = {
        "materialize": "Create each notebook's local .ipynb working copy from its tracked source (never overwrites)",
        "sync": "Sync each notebook's .py source and .ipynb working copy (Jupytext)",
        "notebook": "Open the notebooks in JupyterLab, creating any working copy that is missing",
        "hygiene": "Check that generated or private files are not tracked by Git",
        "versions": "Print the Python, package and tool versions a run depends on",
        "vscode": "Set up VS Code for this checkout (.vscode/settings.json)",
    }
    for command, summary in summaries.items():
        sub = commands.add_parser(command, help=summary, description=summary)
        if command in {"materialize", "sync", "notebook"}:
            sub.add_argument("--config", default="config/reports.toml")
            sub.add_argument("--report", help="Only this report (default: every configured report)")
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
        elif args.command == "materialize":
            materialize_notebooks(root, args.config, args.report, args.destination)
        elif args.command == "sync":
            sync_notebooks(root, args.config, args.report)
        elif args.command == "notebook":
            open_notebooks(root, args.config, args.report, extra)
    except (ValueError, OSError, RuntimeError, KeyError, TypeError, subprocess.CalledProcessError) as error:
        print(f"{type(error).__name__}: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
