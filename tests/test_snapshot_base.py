"""The project-independent snapshot behavior must not depend on the report registry."""
import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from notebook_project import snapshot_base
from notebook_project.snapshot_base import (
    SnapshotBase,
    RESERVED_CAPTURE_NAMES, check_report_ids, describe_input_changes, parse_snapshot_settings, relative_name)


def test_snapshot_base_imports_only_the_copied_runner_and_git_provenance():
    tree = ast.parse(Path(snapshot_base.__file__).read_text())
    package_imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level}
    assert package_imports == {"baseline_runner", "git_provenance"}


def test_settings_default_to_ordered_pixels_and_no_cleanup():
    assert parse_snapshot_settings({}) == ({"png": "pixels", "tsv": "ordered"}, False, 5)


def test_settings_split_retention_from_comparison_policy():
    policy, enabled, keep = parse_snapshot_settings({"tsv": "unordered", "cleanup": {"enabled": True, "keep_newest": 3}})
    assert (policy, enabled, keep) == ({"png": "pixels", "tsv": "unordered"}, True, 3)


@pytest.mark.parametrize("table", [
    {"png": "jpeg"}, {"extra": 1}, {"cleanup": {"keep": 3}}, {"cleanup": {"keep_newest": -1}},
    {"cleanup": {"keep_newest": True}}, {"cleanup": {"enabled": "yes"}},
])
def test_invalid_settings_are_rejected(table):
    with pytest.raises(ValueError):
        parse_snapshot_settings(table)


@pytest.mark.parametrize("name", ["../escape", "/absolute", "a/../b", "a\\b", ""])
def test_manifest_names_must_stay_inside_the_capture(name):
    with pytest.raises(ValueError):
        relative_name(name)


def test_describe_input_changes_names_added_removed_and_changed_files():
    assert describe_input_changes({"a": "1", "b": "1", "c": "1"}, {"a": "1", "b": "2", "d": "1"}) == [
        "b (changed)", "c (removed)", "d (added)"]
    assert describe_input_changes(None, None) == []


def test_report_ids_are_checked_against_the_reserved_capture_names():
    check_report_ids(["synthetic-voting", "other"])
    for name in RESERVED_CAPTURE_NAMES:
        with pytest.raises(ValueError, match="reserved"):
            check_report_ids(["ok", name])


class _Project(SnapshotBase):
    """The smallest project: just reports and members, no registry and no config parsing."""

    def __init__(self, root):
        report = SimpleNamespace(id="r1", source="nb/r1.py", slug="R1", report_files=["R1.md", "R1.docx"])
        other = SimpleNamespace(id="r2", source="nb/r2.py", slug="R2", report_files=["R1.md", "R2.md"])
        self.root, self.reports = root, [report, other]
        self.members = {"r1/default": (report, {"A": 1}), "r1/fast": (report, {"A": 2}), "r2/default": (other, {})}

    # The only members a project must still supply.
    source_inputs = property(lambda self: [])

    def export_report(self, executed, mirror):
        pass

    def notebook_parameters(self, label, notebook_path, mirror):
        return {}


def test_report_driven_defaults_follow_reports_and_members(tmp_path):
    project = _Project(tmp_path)
    assert project.notebook_sources == ((tmp_path / "nb/r1.py", "r1.ipynb"), (tmp_path / "nb/r2.py", "r2.ipynb"))
    assert (project.notebook_source, project.notebook_name) == (tmp_path / "nb/r1.py", "r1.ipynb")
    assert project.notebooks_for_run("r2/default") == ((tmp_path / "nb/r2.py", "r2.ipynb"),)
    assert project.run_settings == {"r1/default": {"parameters": {"A": 1}}, "r1/fast": {"parameters": {"A": 2}},
                                 "r2/default": {"parameters": {}}}
    assert project.required_exports == ("R1.md", "R1.docx", "R2.md")  # unique, in order
    assert project.required_exports_for_run("r2/default") == ("R1.md", "R2.md")
    assert project.self_test_report == Path("r1/default/exports/R1.md")


def test_report_driven_defaults_can_be_adjusted_with_small_hooks(tmp_path):
    class Custom(_Project):
        def notebook_name_for(self, report):
            return Path(report.source).with_suffix(".ipynb").name

        def run_parameters(self, label):
            return {k: v for k, v in super().run_parameters(label).items() if k != "A"}

        def run_environment(self, label):
            return {"FAST": "1"} if label.endswith("/fast") else {}

    project = Custom(tmp_path)
    assert project.notebook_name == "r1.ipynb" and project.notebook_sources[1][1] == "r2.ipynb"
    assert project.run_settings["r1/fast"] == {"parameters": {}, "environment": {"FAST": "1"}}
    assert "environment" not in project.run_settings["r1/default"]


def test_a_new_capture_needs_every_required_export_but_an_existing_one_only_those_it_recorded():
    from notebook_project.baseline_runner import exports_to_check
    record = {"artifact_sha256": {"exports/a.tsv": "x", "notebooks/n.ipynb": "y"}}
    assert exports_to_check(record, ("a.tsv", "b.tsv"), True) == ("a.tsv", "b.tsv")
    assert exports_to_check(record, ("a.tsv", "b.tsv"), False) == ("a.tsv",)
