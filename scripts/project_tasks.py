"""Small portable helpers for tasks that need conditional execution."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from flock.registry import report_entries

CODE_DIR = Path(__file__).resolve().parents[1]
# Ruff and Mypy report problems, as configured in pyproject.toml. Pylance keeps completion and hover only.
VSCODE_SETTINGS = {
    "python.analysis.ignore": ["*"],
    "ruff.importStrategy": "fromEnvironment",
    "mypy-type-checker.importStrategy": "fromEnvironment",
}
VSCODE_EXTENSIONS = ("ms-python.python", "ms-toolsai.jupyter", "charliermarsh.ruff", "ms-python.mypy-type-checker")


def report_sources(report: str | None = None) -> list[Path]:
    """The tracked Python source of one report in config/reports.toml, or of every report (each notebook once)."""
    config = tomllib.loads((CODE_DIR / "config" / "reports.toml").read_text(encoding="utf-8"))
    sources = {entry["id"]: str(entry["source"]) for entry in report_entries(config)}
    if report is not None and report not in sources:
        raise SystemExit(f"Unknown report {report!r}; choose from: {', '.join(sources)}")
    chosen = sources.values() if report is None else [sources[report]]
    return [CODE_DIR / source for source in dict.fromkeys(chosen)]


def materialize(source: Path) -> Path:
    """Create the interactive notebook only when absent; preserve existing edits."""
    notebook = source.with_suffix(".ipynb")
    if not notebook.exists():
        subprocess.run(
            [sys.executable, "-m", "jupytext", "--to", "ipynb", "--output", str(notebook), str(source)],
            cwd=CODE_DIR, check=True,
        )
    return notebook


def vscode() -> None:
    """Add this project's settings to .vscode/settings.json, keeping any others."""
    path = CODE_DIR / ".vscode" / "settings.json"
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


def versions() -> None:
    for command in (
        ["poetry", "--version"],
        [sys.executable, "--version"],
        [sys.executable, "-m", "jupyter", "--version"],
        [sys.executable, "-m", "jupytext", "--version"],
    ):
        subprocess.run(command, cwd=CODE_DIR, check=True)
    if pandoc := shutil.which("pandoc"):
        result = subprocess.run([pandoc, "--version"], text=True, capture_output=True, check=True)
        print(result.stdout.splitlines()[0])
    else:
        print("Pandoc: not installed (required for DOCX export)")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=("notebook", "sync", "vscode", "versions"))
    parser.add_argument("--report", help="report id for notebook and sync (default: every report)")
    args, extra = parser.parse_known_args()
    if extra and args.task != "notebook":
        parser.error(f"unrecognized arguments: {' '.join(extra)}")
    if args.task == "notebook":
        notebooks = [str(materialize(source)) for source in report_sources(args.report)]
        subprocess.run([sys.executable, "-m", "jupyter", "lab", *notebooks, *extra], cwd=CODE_DIR, check=True)
    elif args.task == "sync":
        for source in report_sources(args.report):
            subprocess.run([sys.executable, "-m", "jupytext", "--sync", str(source)], cwd=CODE_DIR, check=True)
    elif args.task == "vscode":
        vscode()
    else:
        versions()


if __name__ == "__main__":
    main()
