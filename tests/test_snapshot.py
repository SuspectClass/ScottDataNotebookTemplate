"""This project's use of the library's snapshot tool, which is tested in CivicNotebookTools."""
from civic_notebook_tools.snapshot.cli import SnapshotCommands

from notebook_project import commands
from notebook_project.config import TemplateReport


def test_snapshots_read_this_projects_reports_and_require_what_they_write(root):
    adapter = commands.ProjectSnapshot.adapter_class(root)
    assert all(isinstance(report, TemplateReport) for report in adapter.reports)
    assert [report.id for report in adapter.reports] == ["synthetic-voting", "synthetic-voting-earlier"]
    assert {"synthetic-voting.md", "synthetic-voting.docx", "synthetic-voting-data-and-methods.docx"} <= set(adapter.required_exports)


def test_the_snapshot_command_is_the_project_group(capsys, monkeypatch):
    ran = []
    monkeypatch.setattr(commands.ProjectSnapshot, "run", lambda self, args: ran.append((type(self), args.command)) or 0)
    assert issubclass(commands.ProjectSnapshot, SnapshotCommands)
    assert commands.snapshot(["verify"]) == 0
    assert ran == [(commands.ProjectSnapshot, "verify")]
