"""This project's report registry; all relative paths start at project_root.

The registry itself is `civic_notebook_tools.project`. To change what a report is or how the
registry is read, change `TemplateReport` or `Registry` here; the functions below use `Registry`.
"""
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from civic_notebook_tools.export.report import DocumentReport, DocumentReportRegistry
from civic_notebook_tools.project.paths import expand_inputs, location_path, relative_path, safe_name
from civic_notebook_tools.project.registry import RESERVED, Report
from civic_notebook_tools.project.worktree import location_base, shared_root

__all__ = ["RESERVED", "Registry", "TemplateReport", "effective_parameters", "expand_inputs", "load_report",
           "load_reports", "location_base", "location_path", "notebook_parameters", "output_directory",
           "relative_path", "safe_name", "shared_root"]


@dataclass(frozen=True, kw_only=True)
class TemplateReport(DocumentReport):
    """A report as this template writes one: Markdown and Word files, and optionally a data and methods guide."""

    input_sources: str | None = None  # a table under the input root saying where each input came from
    guide_location: str | None = None  # the location whose publication the guide's reproduce command names (see storage/guide.py)


class Registry(DocumentReportRegistry):
    """Add this project's changes to the registry here; `check_slug` says which report file names are allowed."""

    report_class = TemplateReport
    # Earlier registries (a past run's saved copy included) listed the run's outputs; they are the notebook's now.
    unused_keys = ("required_artifacts", "required_tables")


def load_report(project_root: Path, config: str = "config/reports.toml", report_id: str = "synthetic-voting") -> TemplateReport:
    return cast(TemplateReport, Registry(project_root, config).report(report_id))


def load_reports(project_root: Path, config: str = "config/reports.toml") -> list[TemplateReport]:
    return cast(list[TemplateReport], Registry(project_root, config).reports())


def output_directory(project_root: Path, report: Report, output_root: Path | str | None = None) -> Path:
    return Registry(project_root).output_directory(report, output_root)


def notebook_parameters(source: Path) -> dict:
    return Registry(source.parent).notebook_parameters(source)


def effective_parameters(project_root: Path, report: Report, overrides: dict | None = None) -> dict:
    return Registry(project_root).effective_parameters(report, overrides)
