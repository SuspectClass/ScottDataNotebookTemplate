"""A folder sealed by notebook_project.seal is what publishing accepts, and it refuses what the seal would not call complete."""

import json

import pytest

from notebook_project.input_files import InputFiles
from notebook_project.run_manifest import mark_mixed
from notebook_project.seal import seal_exports
from notebook_project.storage import LocalStorage, PublishError, publish, verify
from notebook_project.snapshot_adapter import SnapshotAdapter
from tests.demo_project import CONFIG, LABEL as ON


@pytest.fixture
def sealed(tmp_path):
    """A real sealed folder: the seal writes the manifest, not the test."""
    root = tmp_path / "code"
    (root / "config").mkdir(parents=True)
    (root / "config" / "reports.toml").write_text(CONFIG)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "a.csv").write_text("x\n1\n")
    out = tmp_path / "exports" / "demo"
    (out / "sub").mkdir(parents=True)
    (out / "report.md").write_text("hello")
    (out / "sub" / "t.tsv").write_text("t")
    InputFiles(tmp_path / "data", out).file("a.csv")  # the notebook says what it read as it reads it
    adapter = SnapshotAdapter(root, "config/reports.toml", "demo", read_defaults=False)
    adapter.git_at_start = lambda: {"commit": "abc123", "clean": True, "changed_files": []}  # the tree is not a repository
    seal_exports(adapter, ON, out)
    return out


@pytest.fixture
def store(tmp_path):
    return LocalStorage(tmp_path / "published")


def test_a_sealed_folder_publishes_and_verifies(sealed, store):
    result = publish(sealed, store)
    assert sorted(result.written) == ["manifest.json", "report.md", "sub/t.tsv"]
    assert json.loads(store.read("manifest.json")) == json.loads((sealed / "manifest.json").read_text())
    assert verify(store) == []


def test_a_folder_changed_after_it_was_sealed_is_not_published(sealed, store):
    (sealed / "report.md").write_text("edited in a notebook session after the seal")
    with pytest.raises(PublishError, match="changed since it was hashed: report.md"):
        publish(sealed, store)
    assert store.entries() == []


def test_a_folder_that_something_else_wrote_into_is_not_published(sealed, store):
    mark_mixed(sealed, "a re-export")
    with pytest.raises(PublishError, match="status is 'mixed'"):
        publish(sealed, store)


def test_a_sealed_folder_from_an_unclean_tree_needs_permission(sealed, store):
    manifest = json.loads((sealed / "manifest.json").read_text())
    manifest["git"]["clean"] = False
    (sealed / "manifest.json").write_text(json.dumps(manifest))
    with pytest.raises(PublishError, match="clean Git tree"):
        publish(sealed, store)
    publish(sealed, store, allow_dirty=True)
