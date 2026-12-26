"""This project's report registry; all relative paths start at project_root.

The registry itself is `civic_notebook_tools.project`. To change what a report is or how the
registry is read, subclass `Report` or `ReportRegistry` here; the functions below use `Registry`.
"""
from pathlib import Path

from civic_notebook_tools.project.paths import expand_inputs, location_path, relative_path, safe_name
from civic_notebook_tools.project.registry import RESERVED, Report, ReportRegistry
from civic_notebook_tools.project.worktree import location_base, shared_root

__all__ = ["RESERVED", "Report", "Registry", "effective_parameters", "expand_inputs", "load_report", "load_reports",
           "location_base", "location_path", "notebook_parameters", "output_directory", "relative_path", "safe_name",
           "shared_root"]


class Registry(ReportRegistry):
    """Add this project's changes to the registry here."""


def load_report(project_root: Path, config: str = "config/reports.toml", report_id: str = "synthetic-voting") -> Report:
    return Registry(project_root, config).report(report_id)


def load_reports(project_root: Path, config: str = "config/reports.toml") -> list[Report]:
    return Registry(project_root, config).reports()


def output_directory(project_root: Path, report: Report, output_root: Path | str | None = None) -> Path:
    return Registry(project_root).output_directory(report, output_root)


def notebook_parameters(source: Path) -> dict:
    return Registry(source.parent).notebook_parameters(source)


def effective_parameters(project_root: Path, report: Report, overrides: dict | None = None) -> dict:
    return Registry(project_root).effective_parameters(report, overrides)
