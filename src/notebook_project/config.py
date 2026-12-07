"""Explicit report configuration; all relative paths start at project_root."""
import ast
from dataclasses import dataclass, field
from pathlib import Path
import os
import re
import subprocess
import tomllib

import jupytext

RESERVED = {"PROJECT_ROOT", "INPUT_ROOT", "OUTPUT_ROOT", "TEMPLATE_NOTEBOOK_PATH", "REPORT_CONFIG", "REPORT_ID",
            "AUTOMATED_RUN"}  # AUTOMATED_RUN is injected as True by execute and snapshot runs


def safe_name(value: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_-]*", value):
        raise ValueError(f"Unsafe semantic name: {value!r}")
    return value


def relative_path(value: str) -> Path:
    path = Path(value)
    if not value or path.is_absolute() or ".." in path.parts or "\\" in value:
        raise ValueError(f"Expected a safe relative path: {value!r}")
    return path


def location_path(value: str) -> Path:
    """A directory setting, relative to the project root, that may leave the project.

    Data, outputs and snapshots can live beside the repository (``../data``), so ``..``
    is allowed; absolute paths are not, because they would tie the config to one machine.
    """
    path = Path(value)
    if not value or path.is_absolute() or "\\" in value:
        raise ValueError(f"Expected a relative directory path (it may start with ..): {value!r}")
    return path


def _git(root: Path, *args: str) -> list[str]:
    """Output lines of ``git -C root args``; a Git failure is an error, not an empty answer."""
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed in {root}: {result.stderr.strip()} "
                           "(NOTEBOOK_PROJECT_ROOT names the main checkout without asking Git)")
    return result.stdout.splitlines()


def shared_root(project_root: Path) -> Path:
    """The project root of the main checkout, when ``project_root`` is a linked Git worktree.

    ``NOTEBOOK_PROJECT_ROOT`` names it explicitly and wins. Otherwise Git is asked. Outside a
    Git repository, or with Git not installed, there is no worktree and this is ``project_root``
    itself. A Git command that fails inside a repository raises.
    """
    root = project_root.resolve()
    if override := os.environ.get("NOTEBOOK_PROJECT_ROOT"):
        return Path(override).expanduser().resolve()
    if not any((directory / ".git").exists() for directory in (root, *root.parents)):
        return root
    try:
        git_dir, common_dir = (Path(os.path.normpath(root / line)) for line in _git(root, "rev-parse", "--git-dir", "--git-common-dir"))
    except FileNotFoundError:  # Git is not installed
        return root
    if git_dir == common_dir:  # the main checkout (whatever its core.bare says)
        return root
    (top,) = _git(root, "rev-parse", "--show-toplevel")  # only a linked worktree has one to ask for
    return common_dir.parent / root.relative_to(top)


def location_base(project_root: Path, value: str | Path) -> Path:
    """The directory a relative location setting is measured from.

    A location inside the project (``exports``, ``.snapshots``) is measured from the project
    root. One that leaves it holds files kept outside Git, which a worktree shares with its main
    checkout, so it is measured from the main checkout (`shared_root`). After normalizing, a
    relative path leaves the project exactly when it starts with ``..``: ``../data``,
    ``../..`` and ``exports/../../x`` all do.
    """
    if Path(os.path.normpath(value)).parts[:1] == ("..",):
        return shared_root(project_root)
    return project_root.resolve()


def expand_inputs(directory: Path, patterns: list[str]) -> list[Path]:
    """The input files a report declares: exact names, or glob patterns (``*``, ``?``, ``**``).

    Every entry must match at least one file; directories are not inputs. Sorted, no duplicates.
    """
    files: set[Path] = set()
    missing = []
    for pattern in patterns:
        matches = [path for path in directory.glob(pattern) if path.is_file()]
        if not matches:
            missing.append(pattern)
        files.update(matches)
    if missing:
        label = "Required input is missing" if len(missing) == 1 else "Required inputs are missing"
        if not directory.is_dir():
            found = "the directory does not exist"
        else:
            names = sorted(path.name for path in directory.iterdir())
            found = ("it holds " + ", ".join(names[:12]) + (" ..." if len(names) > 12 else "")) if names else "it is empty"
        raise FileNotFoundError(f"{label}: {', '.join(missing)} under {directory} ({found})")
    return sorted(files)


@dataclass(frozen=True)
class Report:
    id: str
    source: str
    slug: str
    title: str
    input_root: str
    inputs: list[str]
    required_templates: list[str]
    required_tables: list[str]
    required_artifacts: list[str]
    guide_sections: list[str] = field(default_factory=list)
    parameters: dict = field(default_factory=dict)  # this report's differences from the notebook's defaults
    modes: dict[str, dict] = field(default_factory=dict)
    output_root: str = "exports"  # report outputs go to <output_root>/<report id>/

    @property
    def figure_names(self) -> list[str]:
        """The figures the report must contain: one per ``media/<name>.png`` in ``required_artifacts``."""
        return [path[len("media/"):-len(".png")] for path in self.required_artifacts
                if path.startswith("media/") and path.endswith(".png")]


def load_report(project_root: Path, config: str = "config/reports.toml", report_id: str = "synthetic-voting") -> Report:
    path = project_root / config
    with path.open("rb") as stream:
        entries = tomllib.load(stream)["reports"]
    seen_ids: set[str] = set()
    seen_slugs: set[str] = set()
    reports = []
    for entry in entries:
        report = Report(**entry)
        safe_name(report.id)
        safe_name(report.slug)
        if report.id in seen_ids or report.slug in seen_slugs:
            raise ValueError("Duplicate report ID or output slug")
        seen_ids.add(report.id)
        seen_slugs.add(report.slug)
        relative_path(report.source)
        location_path(report.input_root)
        location_path(report.output_root)
        for group in (report.inputs, report.required_artifacts, report.required_templates, report.required_tables, report.guide_sections):
            if len(group) != len(set(group)):
                raise ValueError("Duplicate required identifier or artifact")
        for value in report.inputs + report.required_artifacts:
            relative_path(value)
        for value in report.figure_names + report.required_templates + report.required_tables:
            safe_name(value)
        for mode, overrides in report.modes.items():
            safe_name(mode)
            if mode == "default":
                raise ValueError("default mode is implicit; set the notebook's defaults or report.parameters instead")
            if not isinstance(overrides, dict):
                raise ValueError("A mode is a table of parameter overrides")
        if RESERVED.intersection(report.parameters):
            raise ValueError("Report parameters contain reserved runner paths")
        expected = {f"{report.slug}.md", f"{report.slug}.docx"}
        if report.guide_sections:
            expected.update({f"{report.slug}-data-and-methods.md", f"{report.slug}-data-and-methods.docx"})
        expected.update(f"tables/{name}.tsv" for name in report.required_tables)
        if not expected.issubset(report.required_artifacts):
            raise ValueError("Required artifacts must include all report, figure, and table files")
        reports.append(report)
    matches = [report for report in reports if report.id == report_id]
    if not matches:
        raise ValueError(f"Unknown report: {report_id}")
    return matches[0]


def output_directory(project_root: Path, report: Report, output_root: Path | str | None = None) -> Path:
    """Where a report's files and manifest live: ``<output_root>/<report id>/``.

    ``output_root`` defaults to the report's own setting and is relative to the project root
    (to the main checkout's root when it leaves the project, see `location_base`).
    """
    location = output_root or report.output_root
    return (location_base(project_root, location) / location).resolve() / report.id


def load_reports(project_root: Path, config: str = "config/reports.toml") -> list[Report]:
    with (project_root / config).open("rb") as stream:
        entries = tomllib.load(stream)["reports"]
    if not entries:
        raise ValueError("Configure at least one report")
    return [load_report(project_root, config, entry["id"]) for entry in entries]


def notebook_parameters(source: Path) -> dict:
    """Read literal defaults from the notebook's tagged parameters cell."""
    notebook = jupytext.read(source)
    cells = [cell for cell in notebook.cells
             if "parameters" in cell.get("metadata", {}).get("tags", [])]
    if len(cells) != 1 or cells[0].cell_type != "code":
        raise ValueError("Notebook must have exactly one code cell tagged 'parameters'")
    values = {}
    for statement in ast.parse(cells[0].source).body:
        if not isinstance(statement, ast.Assign) or len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
            raise ValueError("Notebook parameter cells may contain only literal assignments")
        try:
            values[statement.targets[0].id] = ast.literal_eval(statement.value)
        except (ValueError, TypeError) as error:
            raise ValueError("Notebook parameter defaults must be literals") from error
    return values


def configured_parameters(report: Report, mode: str = "default") -> dict:
    """What the registry sets for ``report`` in ``mode``: its parameters, then the mode's overrides."""
    if mode != "default" and mode not in report.modes:
        raise ValueError(f"Unknown mode {mode!r} for {report.id}")
    return {**report.parameters, **report.modes.get(mode, {})}


def effective_parameters(project_root: Path, report: Report, mode: str = "default", overrides: dict | None = None) -> dict:
    """The parameters a run of ``report`` in ``mode`` uses.

    The notebook's own literal defaults come first, then the report's ``parameters``, then the
    mode's overrides, then ``overrides``. Every name given at any level must be a parameter the
    notebook has (the runner's reserved names are not configurable), so a typo fails here.
    """
    configured = configured_parameters(report, mode)
    defaults = {name: value for name, value in notebook_parameters(project_root / relative_path(report.source)).items()
                if name not in RESERVED}
    levels = (("The report's parameters", report.parameters), (f"Mode {mode!r}", report.modes.get(mode, {})),
              ("Overrides", overrides or {}))  # checked separately so the message says which level is wrong
    for label, values in levels:
        unknown = sorted(set(values) - set(defaults))
        if unknown:
            raise ValueError(f"{label} for {report.id} name parameters the notebook does not have: {', '.join(unknown)}")
    return {**defaults, **configured, **(overrides or {})}
