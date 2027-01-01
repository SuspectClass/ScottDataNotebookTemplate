"""The notebook's report session writes with this project's report class and into its registry's folder.

The exporter itself is tested in the library.
"""
import json

import nbformat
import pytest
from IPython.core.interactiveshell import InteractiveShell

from notebook_project.config import load_report
from notebook_project.interactive_report import InteractiveReport

SETUP = "from civic_notebook_tools.authoring.report_display import markdown"
CELLS = {"summary": 'markdown("The summary.", "summary")', "overview": 'markdown("The overview.", "overview")'}


@pytest.fixture
def shell():
    shell = InteractiveShell.instance()
    yield shell
    previous = getattr(shell, "_notebook_project_report_capture", None)
    if previous is not None:
        previous.close()


def test_a_partial_export_from_a_session(sample_root, shell, tmp_path):
    report = load_report(sample_root)
    path = tmp_path / "session.ipynb"
    sources = [nbformat.v4.new_markdown_cell("{value}", metadata={"tags": [f"markdown-template:{name}", "report_internal"]})
               for name in CELLS]
    code = [nbformat.v4.new_code_cell(source, id=name) for name, source in {"setup": SETUP, **CELLS}.items()]
    nbformat.write(nbformat.v4.new_notebook(cells=sources + code), path)
    session = InteractiveReport(path, shell=shell)
    shell.run_cell(SETUP, cell_id="setup")
    shell.run_cell(CELLS["summary"], cell_id="summary")  # the overview has not run, and no guide section has
    with pytest.raises(ValueError, match="Cells not run"):
        session.export(report, project_root=sample_root, preview=False)
    destination = session.export(report, project_root=sample_root, allow_partial=True, preview=False)
    assert destination == sample_root.resolve() / "exports" / report.id
    text = (destination / f"{report.slug}.md").read_text()
    assert text.startswith("> **Partial preview, not a finished report.**") and "The summary." in text
    assert (destination / f"{report.slug}.docx").is_file()
    manifest = json.loads((destination / "manifest.json").read_text())
    assert manifest["status"] == "mixed" and any("overview" in item for item in manifest["missing"])
