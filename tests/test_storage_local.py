"""LocalStorage: the reference implementation of the storage interface."""

from datetime import datetime, timedelta, timezone

import pytest

from notebook_project.storage import InvalidPath, LocalStorage, NotFound, VersioningUnsupported
from notebook_project.storage.base import Entry, sha256_hex


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.now += timedelta(minutes=1)
        return self.now


@pytest.fixture
def store(tmp_path):
    return LocalStorage(tmp_path / "loc", clock=Clock())


def test_write_read_stat_and_entries(store):
    entry = store.write("a/b.txt", b"hello")
    assert (entry.path, entry.size, entry.version, entry.id) == ("a/b.txt", 5, "v1", "a/b.txt")
    assert entry.hashes == {"sha256": sha256_hex(b"hello")}
    assert store.read("a/b.txt") == b"hello"
    assert store.stat("a/b.txt") == entry
    assert store.stat("missing") is None
    store.write("a/c.txt", b"x")
    store.write("d.txt", b"y")
    assert [e.path for e in store.entries()] == ["a/b.txt", "a/c.txt", "d.txt"]
    assert [e.path for e in store.entries("a")] == ["a/b.txt", "a/c.txt"]
    assert [e.path for e in store.entries("a/b.txt")] == ["a/b.txt"]
    assert store.entries("nothing") == []


def test_the_head_is_an_ordinary_file_and_history_is_not_listed(store):
    store.write("x/y.txt", b"one")
    store.write("x/y.txt", b"two")
    assert (store.root / "x" / "y.txt").read_bytes() == b"two"
    assert [e.path for e in store.entries()] == ["x/y.txt"]


@pytest.mark.parametrize("bad", ["", "/abs", "../up", "a/../b", "a//b", "a/./b", ".versions/x", "a/.versions/b", "a\\b"])
def test_unsafe_paths_are_rejected(store, bad):
    with pytest.raises(InvalidPath):
        store.write(bad, b"x")
    with pytest.raises(InvalidPath):
        store.read(bad)


def test_update_makes_a_new_version_with_the_same_id(store):
    first = store.write("f.bin", b"one")
    second = store.write("f.bin", b"two")
    assert second.id == first.id
    assert (first.version, second.version) == ("v1", "v2")
    assert store.read("f.bin") == b"two"
    assert store.read("f.bin", "v1") == b"one"
    history = store.versions("f.bin")
    assert [v.id for v in history] == ["v1", "v2"]
    assert [v.size for v in history] == [3, 3]
    assert history[0].created < history[1].created
    assert history[1].hashes == {"sha256": sha256_hex(b"two")}


def test_identical_content_still_creates_a_version(store):
    store.write("f", b"same")
    store.write("f", b"same")
    assert [v.id for v in store.versions("f")] == ["v1", "v2"]


def test_entry_matches_only_when_a_known_hash_agrees():
    entry = Entry("f", 3, {"sha256": sha256_hex(b"abc")})
    assert entry.matches(b"abc") and not entry.matches(b"abd")
    assert not Entry("f", 3, {}).matches(b"abc")
    assert not Entry("f", 3, {"crc32": "00"}).matches(b"abc")


def test_restore_writes_old_content_as_a_new_head_version(store):
    store.write("f", b"one")
    store.write("f", b"two")
    entry = store.restore("f", "v1")
    assert (entry.version, entry.id) == ("v3", "f")
    assert store.read("f") == b"one"
    assert [v.id for v in store.versions("f")] == ["v1", "v2", "v3"]
    assert store.read("f", "v2") == b"two"  # history is never rewritten


def test_pin_and_write_with_pin(store):
    store.write("f", b"one")
    store.write("f", b"two", pin=True)
    assert [v.pinned for v in store.versions("f")] == [False, True]
    store.pin("f", "v1")
    assert [v.pinned for v in store.versions("f")] == [True, True]
    with pytest.raises(NotFound):
        store.pin("f", "v9")


def test_missing_paths_and_versions(store):
    with pytest.raises(NotFound):
        store.read("nope")
    with pytest.raises(NotFound):
        store.versions("nope")
    with pytest.raises(NotFound):
        store.delete("nope")
    store.write("f", b"x")
    with pytest.raises(NotFound):
        store.read("f", "v7")


def test_delete_removes_head_history_and_empty_directories(store):
    store.write("d/e/f", b"one")
    store.write("d/e/f", b"two")
    store.delete("d/e/f")
    assert store.stat("d/e/f") is None
    assert not (store.root / "d").exists()
    assert not (store.root / ".versions" / "d").exists()
    store.write("d/e/f", b"fresh")
    assert [v.id for v in store.versions("d/e/f")] == ["v1"]


def test_a_file_placed_without_history_is_adopted_as_v1(store):
    (store.root / "dropped.txt").write_bytes(b"from outside")
    entry = store.stat("dropped.txt")
    assert entry is not None and entry.version == "v1"
    assert store.read("dropped.txt", "v1") == b"from outside"
    store.write("dropped.txt", b"new")
    assert [v.id for v in store.versions("dropped.txt")] == ["v1", "v2"]
    assert store.read("dropped.txt", "v1") == b"from outside"
    assert store.read("dropped.txt") == b"new"


def test_an_unversioned_location_has_no_history(tmp_path):
    plain = LocalStorage(tmp_path / "plain", versioned=False)
    assert "versioning" not in plain.capabilities
    plain.write("f", b"one")
    entry = plain.write("f", b"two")
    assert plain.read("f") == b"two" and entry.id == "f"
    for call in (lambda: plain.versions("f"), lambda: plain.pin("f", "v1"),
                 lambda: plain.restore("f", "v1"), lambda: plain.read("f", "v1")):
        with pytest.raises(VersioningUnsupported):
            call()
    assert not (plain.root / ".versions").exists()


def test_a_local_file_is_downloadable_from_its_file_url_and_the_template_keeps_its_placeholder(tmp_path):
    from urllib.parse import unquote, urlparse

    store = LocalStorage(tmp_path / "folder with spaces")
    template = store.download_url("{id}")
    assert template.startswith("file:///") and template.endswith("/folder%20with%20spaces/{id}")
    url = store.download_url("sub dir/a.txt")
    assert unquote(urlparse(url).path) == str((tmp_path / "folder with spaces").resolve() / "sub dir" / "a.txt")
    assert store.reference("publication.json") == store.download_url("publication.json")
