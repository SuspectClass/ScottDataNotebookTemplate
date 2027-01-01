import os
import matplotlib
matplotlib.use("Agg")
from pathlib import Path
import shutil
import pytest
from notebook_project.config import load_report

# Git sets these for the hooks it runs, pre-push from a linked worktree among them. Inherited here, they
# would point the tests' Git commands at the real repository instead of their temporary ones.
for _name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_PREFIX"):
    os.environ.pop(_name, None)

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
def adapter(tmp_path):
    """A snapshot adapter for a small throwaway project with one report, "demo"."""
    from notebook_project.snapshot_adapter import SnapshotAdapter
    from tests.demo_project import CONFIG

    root = tmp_path / "code"
    (root / "config").mkdir(parents=True)
    (root / "config" / "reports.toml").write_text(CONFIG)
    return SnapshotAdapter(root, "config/reports.toml", "demo", read_defaults=False)

