from pathlib import Path

from notebook_project import labels
from notebook_project.runner import commit_summary
from civic_notebook_tools.provenance.run_manifest import MANIFEST_FILE


def test_rows_are_aligned_folders_are_absolute_and_empty_rows_are_skipped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = labels.lines(("Run", Path("a/../b")), ("Exports (baseline)", "text"), ("Review", None))
    assert out == f"Run:                 {tmp_path.resolve()}/b\nExports (baseline):  text"


def test_a_runs_commit_and_whether_the_tree_was_clean_are_summarised(tmp_path):
    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": "b7e47ac1234", "clean": true}}')
    assert commit_summary(tmp_path) == "b7e47ac (clean)"
    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": "b7e47ac1234", "clean": false}}')
    assert commit_summary(tmp_path) == "b7e47ac (unclean)"
    (tmp_path / MANIFEST_FILE).write_text("{}")
    assert commit_summary(tmp_path) is None
