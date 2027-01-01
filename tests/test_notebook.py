"""Explicit integration invocation; default checks run the reports in tests/template."""
import os
from pathlib import Path
import pytest
from notebook_project.config import load_reports
from notebook_project.runner import ProjectRunner


@pytest.mark.integration
def test_explicit_snapshot(root, tmp_path):
    value = os.environ.get("NOTEBOOK_INPUT_ROOT")
    if not value:
        pytest.fail("Set NOTEBOOK_INPUT_ROOT to a compatible saved input snapshot; see examples/data/README.md")
    for report in load_reports(root):
        run = ProjectRunner(root).execute(report.id, input_root=Path(value), output_root=tmp_path / "integration")
        assert (run / "manifest.json").is_file()
