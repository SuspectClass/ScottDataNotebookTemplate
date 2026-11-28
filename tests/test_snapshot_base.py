"""The project-independent snapshot behavior must not depend on the report registry."""
import ast
from pathlib import Path

import pytest

from notebook_project import snapshot_base
from notebook_project.snapshot_base import (
    RESERVED_CAPTURE_NAMES, check_report_ids, describe_input_changes, parse_snapshot_settings, relative_name)


def test_snapshot_base_imports_only_the_copied_runner():
    tree = ast.parse(Path(snapshot_base.__file__).read_text())
    package_imports = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level}
    assert package_imports == {"baseline_runner"}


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
