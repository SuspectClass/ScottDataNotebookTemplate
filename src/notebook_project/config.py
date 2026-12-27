"""This project's report registry; all relative paths start at project_root.

The registry itself is `civic_notebook_tools.project`. To change what a report is or how the
registry is read, change `TemplateReport` or `Registry` here; the functions below use `Registry`.
"""
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from civic_notebook_tools.project.paths import expand_inputs, location_path, relative_path, safe_name
from civic_notebook_tools.project.registry import RESERVED, Report, ReportRegistry
from civic_notebook_tools.project.worktree import location_base, shared_root

__all__ = ["RESERVED", "Registry", "TemplateReport", "effective_parameters", "expand_inputs", "load_report",
           "load_reports", "location_base", "location_path", "notebook_parameters", "output_directory",
           "relative_path", "safe_name", "shared_root"]


@dataclass(frozen=True, kw_only=True)
class TemplateReport(Report):
    """A report as this template writes one: Markdown and Word files, and optionally a data and methods guide."""

    slug: str  # the report's file name
    required_templates: list[str]
    guide_sections: list[str] = field(default_factory=list)
    input_sources: str | None = None  # a table under the input root saying where each input came from
    guide_location: str | None = None  # the location whose publication the guide's reproduce command names (see storage/guide.py)

    @property
    def report_files(self) -> list[str]:
        """The files every run of the report writes whatever its contents: the report, and the guide when it has one.

        Figures and tables are not listed anywhere: each is written where the notebook renders it.
        """
        files = [f"{self.slug}.md", f"{self.slug}.docx"]
        if self.guide_sections:
            files += [f"{self.slug}-data-and-methods.md", f"{self.slug}-data-and-methods.docx"]
        return files


class Registry(ReportRegistry):
    """Add this project's changes to the registry here."""

    report_class = TemplateReport
    # Earlier registries (a past run's saved copy included) listed the run's outputs; they are the notebook's now.
    unused_keys = ("required_artifacts", "required_tables")

    def check_slug(self, slug: str) -> None:
        """Override to allow other report file names."""
        safe_name(slug)

    def make_report(self, entry: dict) -> TemplateReport:
        report = cast(TemplateReport, super().make_report(entry))
        self.check_slug(report.slug)
        for group in (report.required_templates, report.guide_sections):
            if len(group) != len(set(group)):
                raise ValueError("Duplicate required identifier")
        for value in report.required_templates:
            safe_name(value)
        return report

    def check_reports(self, reports: list[Report]) -> None:
        super().check_reports(reports)
        if len({cast(TemplateReport, report).slug for report in reports}) != len(reports):
            raise ValueError("Duplicate report output slug")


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
