from notebook_project.runner import commit_summary
from civic_notebook_tools.provenance.run_manifest import MANIFEST_FILE


def test_a_runs_commit_and_whether_the_tree_was_clean_are_summarised(tmp_path):
    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": "b7e47ac1234", "clean": true}}')
    assert commit_summary(tmp_path) == "b7e47ac (clean)"
    (tmp_path / MANIFEST_FILE).write_text('{"git": {"commit": "b7e47ac1234", "clean": false}}')
    assert commit_summary(tmp_path) == "b7e47ac (unclean)"
    (tmp_path / MANIFEST_FILE).write_text("{}")
    assert commit_summary(tmp_path) is None
