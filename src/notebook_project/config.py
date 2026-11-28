"""Explicit report configuration; all relative paths start at project_root."""
from dataclasses import dataclass, field
from pathlib import Path
import re
import tomllib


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
    parameters: dict
    figures: dict[str, str]
    required_templates: list[str]
    required_tables: list[str]
    required_artifacts: list[str]
    guide_sections: list[str] = field(default_factory=list)
    modes: dict[str, dict] = field(default_factory=dict)
    output_root: str = "exports"  # report outputs go to <output_root>/<report id>/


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
        for value in list(report.figures) + report.required_templates + report.required_tables:
            safe_name(value)
        if not all(isinstance(v, str) and v.strip() for v in report.figures.values()):
            raise ValueError("Every figure requires descriptive alt text")
        for mode, overrides in report.modes.items():
            safe_name(mode)
            if mode == "default":
                raise ValueError("default mode is implicit; set report.parameters instead")
            if not isinstance(overrides, dict) or set(overrides) - set(report.parameters):
                raise ValueError("Mode overrides must use declared report parameters")
        if RESERVED.intersection(report.parameters):
            raise ValueError("Report parameters contain reserved runner paths")
        expected = {f"{report.slug}.md", f"{report.slug}.docx"}
        if report.guide_sections:
            expected.update({f"{report.slug}-data-and-methods.md", f"{report.slug}-data-and-methods.docx"})
        for section in report.guide_sections:
            if not re.fullmatch(r"[0-9]+-[a-z][a-z0-9_-]*", section):
                raise ValueError("Invalid guide section identifier")
        if len({int(s.split("-", 1)[0]) for s in report.guide_sections}) != len(report.guide_sections):
            raise ValueError("Duplicate guide section order")
        expected.update(f"media/{name}.png" for name in report.figures)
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

    ``output_root`` defaults to the report's own setting and is relative to the project root.
    """
    return (project_root.resolve() / (output_root or report.output_root)).resolve() / report.id


def load_reports(project_root: Path, config: str = "config/reports.toml") -> list[Report]:
    with (project_root / config).open("rb") as stream:
        entries = tomllib.load(stream)["reports"]
    if not entries:
        raise ValueError("Configure at least one report")
    return [load_report(project_root, config, entry["id"]) for entry in entries]


def effective_parameters(report: Report, mode: str = "default", overrides: dict | None = None) -> dict:
    if mode != "default" and mode not in report.modes:
        raise ValueError(f"Unknown mode {mode!r} for {report.id}")
    supplied = overrides or {}
    if set(supplied) - set(report.parameters):
        raise ValueError("Overrides must use declared report parameters")
    return {**report.parameters, **report.modes.get(mode, {}), **supplied}
