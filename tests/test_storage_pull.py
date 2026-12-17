"""Pulling a publication back into a local directory."""

import pytest

from notebook_project.storage import LocalStorage, PublishError, publish, rollback
from notebook_project.storage.pull import pull
from tests.test_storage_publication import MANIFEST, REPORT, TABLE, Clock, make_folder


@pytest.fixture
def published(tmp_path):
    folder = make_folder(tmp_path / "folder")
    store = LocalStorage(tmp_path / "loc", clock=Clock())
    publish(folder, store, now=Clock())
    return folder, store


def test_a_pull_reproduces_the_published_folder(tmp_path, published):
    folder, store = published
    result = pull(store, tmp_path / "pulled")
    pulled = tmp_path / "pulled"
    assert result.files == 3
    assert (pulled / MANIFEST).read_bytes() == (folder / MANIFEST).read_bytes()
    for name in (REPORT, TABLE):
        assert (pulled / name).read_bytes() == (folder / name).read_bytes()
    assert (pulled / "publication.json").is_file()
    assert result.bytes == sum(p.stat().st_size for p in pulled.rglob("*") if p.is_file() and p.name != "publication.json")


def test_a_pull_needs_a_new_or_empty_destination(tmp_path, published):
    _, store = published
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "mine.txt").write_text("keep")
    with pytest.raises(PublishError, match="new or empty"):
        pull(store, busy)
    assert [p.name for p in busy.iterdir()] == ["mine.txt"]
    empty = tmp_path / "empty"
    empty.mkdir()
    pull(store, empty)  # fine


def test_a_pull_writes_nothing_if_any_file_does_not_match(tmp_path, published):
    _, store = published
    (store.root / REPORT).write_bytes(b"tampered outside the storage API")
    store.write(REPORT, b"changed after the publication")
    with pytest.raises(PublishError, match="nothing was written.*content differs.*report.md"):
        pull(store, tmp_path / "pulled")
    assert not (tmp_path / "pulled").exists()


def test_a_pull_of_an_older_publication_reads_the_versions_it_names(tmp_path, published):
    folder, store = published
    second = make_folder(tmp_path / "f2", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    publish(second, store, now=Clock())
    head = pull(store, tmp_path / "head")
    assert (tmp_path / "head" / REPORT).read_bytes() == b"report v2"
    older = pull(store, tmp_path / "older", version="v1")
    assert (tmp_path / "older" / REPORT).read_bytes() == b"report"
    assert (tmp_path / "older" / MANIFEST).read_bytes() == (folder / MANIFEST).read_bytes()
    assert older.publication != head.publication


def test_a_pull_after_a_rollback_gets_the_restored_content(tmp_path, published):
    folder, store = published
    second = make_folder(tmp_path / "f2", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    publish(second, store, now=Clock())
    rollback(store, "v1", now=Clock())
    pull(store, tmp_path / "after")
    assert (tmp_path / "after" / REPORT).read_bytes() == b"report"
    assert (tmp_path / "after" / MANIFEST).read_bytes() == (folder / MANIFEST).read_bytes()
