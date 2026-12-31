import os
import matplotlib
matplotlib.use("Agg")
from pathlib import Path
import shutil
import nbformat
import pytest
from notebook_project.config import load_report
from civic_notebook_tools.authoring.report_display import MIME

# Git sets these for the hooks it runs, pre-push from a linked worktree among them. Inherited here, they
# would point the tests' Git commands at the real repository instead of their temporary ones.
for _name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX"):
    os.environ.pop(_name, None)

# What the fixture notebook renders (nothing declares them: the exporter writes each where it is rendered).
TABLES = ("election_summary", "precinct_summary")
FIGURES = ("election_participation", "precinct_participation")


@pytest.fixture(autouse=True)
def _no_inherited_guide_location(monkeypatch):
    """A run looks up the guide's publication in the checkout's config, which may name a Google Drive folder; tests
    that run the report give it themselves (or test the lookup directly)."""
    monkeypatch.setattr("civic_notebook_tools.runner.runner.guide_publication", lambda *args: "")


@pytest.fixture
def root():
    return Path(__file__).resolve().parents[1]


@pytest.fixture
def sample_root(tmp_path):
    """A small project of the tests' own (see `sample_project`); a module uses it by overriding `root`."""
    from tests.sample_project import make_sample_project
    return make_sample_project(tmp_path / "sample project")


@pytest.fixture
def inputs(root, tmp_path):
    destination = tmp_path / "input snapshot"
    shutil.copytree(root / "examples/data", destination)
    return destination


@pytest.fixture
def report(root):
    return load_report(root)


@pytest.fixture
def executed(tmp_path, report):
    cells = [nbformat.v4.new_markdown_cell("# Test report"),
             nbformat.v4.new_markdown_cell("PRIVATE_INTERNAL", metadata={"tags": ["report_internal"]})]
    for name in report.required_templates:
        cells.append(nbformat.v4.new_markdown_cell("{value}", metadata={"tags": [f"markdown-template:{name}"]}))
        cell = nbformat.v4.new_code_cell("render()", execution_count=1)
        cell.outputs = [nbformat.v4.new_output("display_data", data={MIME: {"kind": "markdown", "name": name, "text": f"Rendered {name}"}})]
        cells.append(cell)
    for name in TABLES:
        cell = nbformat.v4.new_code_cell("table()", execution_count=2)
        cell.outputs = [nbformat.v4.new_output("display_data", data={MIME: {"kind": "table", "name": name, "text": "| Count |\n| --- |\n| 40 |", "tsv": "Count\n40\n"}})]
        cells.append(cell)
    import base64
    import io
    import matplotlib.pyplot as plt
    for name in FIGURES:
        fig, ax = plt.subplots()
        ax.plot([0, 1], [0, 1])
        stream = io.BytesIO()
        fig.savefig(stream, format="png")
        plt.close(fig)
        cell = nbformat.v4.new_code_cell("plot()", execution_count=3)
        cell.outputs = [nbformat.v4.new_output("display_data", data={MIME: {"kind": "figure", "name": name, "alt": f"Alt text for {name}", "png": base64.b64encode(stream.getvalue()).decode()}})]
        cells.append(cell)
    for name in report.guide_sections:
        cell = nbformat.v4.new_code_cell("guide()", execution_count=4)
        cell.outputs = [nbformat.v4.new_output("display_data", data={MIME: {"kind": "guide", "name": name, "text": f"Guide detail {name}" if name != report.guide_sections[0] else f"# Test guide title\n\nGuide detail {name}"}})]
        cells.append(cell)
    diagnostic = nbformat.v4.new_code_cell("print('QA')", execution_count=4)
    diagnostic.outputs = [nbformat.v4.new_output("stream", name="stdout", text="PRIVATE_QA_OUTPUT")]
    cells.append(diagnostic)
    path = tmp_path / "saved notebook.ipynb"
    nbformat.write(nbformat.v4.new_notebook(cells=cells), path)
    return path


@pytest.fixture
def adapter(tmp_path):
    """A snapshot adapter for a small throwaway project with one report, "demo"."""
    from notebook_project.snapshot_adapter import SnapshotAdapter
    from tests.demo_project import CONFIG

    root = tmp_path / "code"
    (root / "config").mkdir(parents=True)
    (root / "config" / "reports.toml").write_text(CONFIG)
    return SnapshotAdapter(root, "config/reports.toml", "demo", read_defaults=False)

