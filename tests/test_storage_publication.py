"""Publishing a sealed export folder, history, rollback and verification."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from notebook_project.storage import (
    MANIFEST,
    PUBLICATION,
    InvalidPath,
    LocalStorage,
    PublishError,
    Version,
    history,
    publish,
    read_publication,
    rollback,
    verify,
)
from notebook_project.storage.publication import unlisted_files
from notebook_project.storage.base import sha256_hex

REPORT, TABLE = "report.md", "tables/a.tsv"


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        self.now += timedelta(minutes=1)
        return self.now


def make_folder(root, files=None, *, status="complete", clean=True, unredacted_inputs=(), manifest_extra=None):
    """A folder shaped like `civic_notebook_tools.provenance.seal` output: the artifacts plus manifest.json."""
    files = files if files is not None else {REPORT: b"report", TABLE: b"a\t1\n"}
    root.mkdir(parents=True, exist_ok=True)
    for relative, data in files.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    manifest = {"schema_version": 3, "kind": "run", "status": status,
                "git": {"commit": "abc123", "clean": clean},
                "inputs": {"in.csv": "00"}, "environment_matches_lock": True,
                "artifacts": {relative: sha256_hex(data) for relative, data in files.items()},
                **(manifest_extra or {})}
    if unredacted_inputs is not None:  # None models a manifest made before the check existed
        manifest["unredacted_inputs"] = list(unredacted_inputs)
    (root / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return root


@pytest.fixture
def folder(tmp_path):
    return make_folder(tmp_path / "folder")


@pytest.fixture
def store(tmp_path):
    return LocalStorage(tmp_path / "loc", clock=Clock())


def paths(storage):
    return [e.path for e in storage.entries()]


def test_publish_copies_manifest_verbatim_and_only_listed_artifacts(folder, store):
    (folder / "scratch.txt").write_bytes(b"not listed")
    result = publish(folder, store, git_remote="https://example.org/repo.git", now=Clock())
    assert paths(store) == [MANIFEST, PUBLICATION, REPORT, TABLE]
    assert store.read(MANIFEST) == (folder / MANIFEST).read_bytes()  # byte for byte
    assert result.changed and result.unchanged == [] and result.orphaned == []
    assert result.strays == ["scratch.txt"]

    publication = read_publication(store)
    assert publication["schema"] == 1
    assert publication["git_remote"] == "https://example.org/repo.git"
    assert publication["manifest_sha256"] == sha256_hex((folder / MANIFEST).read_bytes())
    listed = {f["path"]: f for f in publication["files"]}
    assert set(listed) == {MANIFEST, REPORT, TABLE}
    record = listed[REPORT]
    assert record["sha256"] == sha256_hex(b"report") and record["version"] == "v1"
    assert record["id"] == REPORT and record["size"] == 6
    assert [f["path"] for f in publication["files"]] == sorted(listed)
    assert verify(store) == []


def test_republishing_the_same_folder_creates_no_new_versions(folder, store):
    publish(folder, store, now=Clock())
    again = publish(folder, store, now=Clock())
    assert not again.changed and again.written == []
    assert len(again.unchanged) == 3
    for entry in store.entries():
        assert [v.id for v in store.versions(entry.path)] == ["v1"], entry.path


def test_the_data_a_publication_names_is_part_of_what_makes_a_new_one(folder, store):
    where = {"url": "gdrive:abc", "record_id": "r1"}
    first = publish(folder, store, data=where, now=Clock())
    assert first.publication["data"] == where
    assert not publish(folder, store, data=where, now=Clock()).changed
    moved = publish(folder, store, data={**where, "record_id": "r2"}, now=Clock())
    assert moved.changed and read_publication(store)["data"]["record_id"] == "r2"
    assert "data" not in publish(folder, LocalStorage(store.root.parent / "other"), now=Clock()).publication


def test_an_update_writes_only_what_changed_and_keeps_ids(tmp_path, store):
    publish(make_folder(tmp_path / "f1"), store, now=Clock())
    ids_before = {e.path: e.id for e in store.entries()}
    second = make_folder(tmp_path / "f2", {REPORT: b"report v2", TABLE: b"a\t1\n"})
    result = publish(second, store, now=Clock())
    assert sorted(result.written) == [MANIFEST, REPORT]
    assert result.changed
    assert {e.path: e.id for e in store.entries()} == ids_before
    assert [v.id for v in store.versions(REPORT)] == ["v1", "v2"]
    assert [v.id for v in store.versions(TABLE)] == ["v1"]
    assert [v.id for v in store.versions(PUBLICATION)] == ["v1", "v2"]
    assert verify(store) == []


def test_publishing_pins_versions_unless_told_not_to(folder, tmp_path):
    pinned = LocalStorage(tmp_path / "p")
    publish(folder, pinned, now=Clock())
    assert all(v.pinned for e in pinned.entries() for v in pinned.versions(e.path))
    loose = LocalStorage(tmp_path / "q")
    publish(folder, loose, pin=False, now=Clock())
    assert not any(v.pinned for e in loose.entries() for v in loose.versions(e.path))


def test_nothing_is_written_when_a_listed_file_is_missing_or_differs(folder, store):
    (folder / TABLE).unlink()
    with pytest.raises(PublishError, match="missing: tables/a.tsv"):
        publish(folder, store)
    assert paths(store) == []
    (folder / TABLE).write_bytes(b"tampered")
    with pytest.raises(PublishError, match="changed since it was hashed: tables/a.tsv"):
        publish(folder, store)
    assert paths(store) == []


def test_a_listed_file_that_is_a_symlink_is_refused(folder, store, tmp_path):
    outside = tmp_path / "outside.tsv"
    outside.write_bytes((folder / TABLE).read_bytes())  # same content, so only the symlink gives it away
    (folder / TABLE).unlink()
    (folder / TABLE).symlink_to(outside)
    with pytest.raises(PublishError, match="is a symlink: tables/a.tsv"):
        publish(folder, store)
    assert paths(store) == []


def test_strict_publishing_refuses_files_the_manifest_does_not_list(folder, store):
    (folder / "extra.tsv").write_bytes(b"stray")
    with pytest.raises(PublishError, match="not in the manifest: extra.tsv"):
        publish(folder, store, strict=True)
    assert paths(store) == []


def test_a_folder_that_is_not_complete_is_refused(tmp_path, store):
    mixed = make_folder(tmp_path / "m", status="mixed", manifest_extra={"mixed_reason": "extra file x.tsv"})
    with pytest.raises(PublishError, match=r"status is 'mixed', not 'complete' \(extra file x.tsv\)"):
        publish(mixed, store)
    failed = make_folder(tmp_path / "f", status="failed",
                         manifest_extra={"failure": {"message": "a run started and has not finished"}})
    with pytest.raises(PublishError, match="status is 'failed'.*has not finished"):
        publish(failed, store)
    assert paths(store) == []


def test_a_manifest_that_is_not_a_run_manifest_is_refused(tmp_path, store):
    other = make_folder(tmp_path / "o", manifest_extra={"kind": "capture"})
    with pytest.raises(PublishError, match="not a run manifest"):
        publish(other, store)


def test_a_dirty_run_is_refused_unless_allowed(tmp_path, store):
    dirty = make_folder(tmp_path / "dirty", clean=False)
    with pytest.raises(PublishError, match="clean Git tree"):
        publish(dirty, store)
    assert paths(store) == []
    publish(dirty, store, allow_dirty=True, now=Clock())
    assert MANIFEST in paths(store)


def test_a_run_whose_environment_did_not_match_the_lock_is_refused(tmp_path, store):
    drifted = make_folder(tmp_path / "d", manifest_extra={"environment_matches_lock": False})
    with pytest.raises(PublishError, match="did not match poetry.lock"):
        publish(drifted, store)


def test_a_run_with_inputs_from_an_unredacted_directory_is_refused(tmp_path, store):
    folder = make_folder(tmp_path / "c", unredacted_inputs=["novi/a.csv", "novi/b.csv"])
    with pytest.raises(PublishError, match=r"2 input file\(s\) are under a directory marked \.unredacted, e\.g\. novi/a\.csv"):
        publish(folder, store)
    assert paths(store) == []


def test_a_manifest_without_the_unredacted_check_is_refused(tmp_path, store):
    folder = make_folder(tmp_path / "c", unredacted_inputs=None)
    with pytest.raises(PublishError, match="predates the unredacted-input check"):
        publish(folder, store)
    assert paths(store) == []


def test_a_manifest_with_local_paths_is_refused(tmp_path, store):
    leaky = make_folder(tmp_path / "leaky", manifest_extra={"note": {"where": "/Users/someone/project"}})
    with pytest.raises(PublishError, match="local paths"):
        publish(leaky, store)
    relative_only = make_folder(tmp_path / "ok", manifest_extra={"git2": {"changed_files": ["scripts/a.py"]}})
    publish(relative_only, store, now=Clock())


def test_artifact_paths_cannot_escape_the_folder(tmp_path, store):
    folder = make_folder(tmp_path / "c")
    manifest = json.loads((folder / MANIFEST).read_text())
    manifest["artifacts"]["../../evil"] = "00"
    (folder / MANIFEST).write_text(json.dumps(manifest))
    with pytest.raises(InvalidPath):
        publish(folder, store)
    assert paths(store) == []


def test_a_folder_without_a_manifest_or_artifacts_is_refused(tmp_path, store):
    with pytest.raises(PublishError, match="Not a sealed export folder"):
        publish(tmp_path / "empty", store)
    bare = make_folder(tmp_path / "bare", {})
    with pytest.raises(PublishError, match="lists no artifacts"):
        publish(bare, store)


def test_updating_a_location_with_no_history_needs_explicit_permission(folder, tmp_path):
    plain = LocalStorage(tmp_path / "plain", versioned=False)
    publish(folder, plain, now=Clock())  # a first publish has nothing to lose
    with pytest.raises(PublishError, match="no version history"):
        publish(folder, plain)
    publish(folder, plain, allow_unversioned=True, now=Clock())


def two_publications(tmp_path, store):
    clock = Clock()
    first = make_folder(tmp_path / "f1")
    publish(first, store, now=clock)
    second = make_folder(tmp_path / "f2", {REPORT: b"report v2", TABLE: b"a\t1\n", "new.tsv": b"n\n"})
    publish(second, store, now=clock)
    return first, second


def test_history_lists_publications_newest_first(tmp_path, store):
    two_publications(tmp_path, store)
    rows = history(store)
    assert [r["version"] for r in rows] == ["v2", "v1"]
    assert [r["files"] for r in rows] == [4, 3]
    assert rows[0]["published_at"] > rows[1]["published_at"]
    assert all(r["restored_from"] is None for r in rows)


def test_rollback_restores_content_via_versions_and_records_itself(tmp_path, store):
    first, _ = two_publications(tmp_path, store)
    result = rollback(store, "v1", now=Clock())

    assert sorted(result.restored) == [MANIFEST, REPORT]
    assert TABLE in result.unchanged
    assert store.read(REPORT) == b"report"
    assert store.read(MANIFEST) == (first / MANIFEST).read_bytes()
    assert result.orphaned == ["new.tsv"]  # still there, no longer published
    assert store.read("new.tsv") == b"n\n"

    # Restoring wrote new head versions; nothing in history was rewritten.
    assert [v.id for v in store.versions(REPORT)] == ["v1", "v2", "v3"]
    assert store.read(REPORT, "v2") == b"report v2"
    head = read_publication(store)
    assert head["restored_from"]["version"] == "v1"
    assert {f["path"] for f in head["files"]} == {f["path"] for f in read_publication(store, "v1")["files"]}
    assert verify(store) == []
    assert [r["version"] for r in history(store)] == ["v3", "v2", "v1"]


def test_a_rollback_can_be_undone_by_rolling_back_again(tmp_path, store):
    two_publications(tmp_path, store)
    rollback(store, "v1", now=Clock())
    rollback(store, "v2", now=Clock())
    assert store.read(REPORT) == b"report v2"
    assert store.read("new.tsv") == b"n\n"
    assert verify(store) == []


class Forgetful(LocalStorage):
    """A location whose history has lost some versions (expired, deleted)."""

    forgotten: set[tuple[str, str]] = set()

    def versions(self, path):
        return [v for v in super().versions(path) if (path, v.id) not in self.forgotten]


def test_a_rollback_that_cannot_complete_changes_nothing(tmp_path):
    store = Forgetful(tmp_path / "loc", clock=Clock())
    two_publications(tmp_path, store)
    store.forgotten = {(REPORT, "v1")}
    before = {e.path: e.version for e in store.entries()}
    with pytest.raises(PublishError, match="nothing was changed.*report.md version v1 is no longer available"):
        rollback(store, "v1", now=Clock())
    assert {e.path: e.version for e in store.entries()} == before
    assert [r["version"] for r in history(store)] == ["v2", "v1"]


class Md5Only(LocalStorage):
    """A location whose old versions report no sha256, like Drive revisions."""

    def versions(self, path):
        return [Version(v.id, v.created, v.size, {"md5": "not-sha256"}, v.pinned) for v in super().versions(path)]


def test_a_rollback_checks_the_content_of_versions_that_report_no_sha256(tmp_path):
    store = Md5Only(tmp_path / "loc", clock=Clock())
    first, _ = two_publications(tmp_path, store)
    rollback(store, "v1", now=Clock())
    assert store.read(REPORT) == b"report" and store.read(MANIFEST) == (first / MANIFEST).read_bytes()
    assert verify(store) == []


def test_a_rollback_refuses_a_version_whose_content_changed_even_if_it_reports_no_sha256(tmp_path):
    store = Md5Only(tmp_path / "loc", clock=Clock())
    two_publications(tmp_path, store)
    (tmp_path / "loc" / ".versions" / REPORT / "v1").write_bytes(b"changed behind our back")
    before = {e.path: e.version for e in store.entries()}
    with pytest.raises(PublishError, match="nothing was changed.*report.md version v1 no longer has the published content"):
        rollback(store, "v1", now=Clock())
    assert {e.path: e.version for e in store.entries()} == before


def test_verify_reports_drift_from_an_interrupted_publish(folder, store):
    publish(folder, store, now=Clock())
    assert verify(store) == []
    store.write(REPORT, b"written after the publication")
    problems = verify(store)
    assert len(problems) == 1 and problems[0].startswith("drift: ") and "report.md" in problems[0]
    store.delete(TABLE)
    assert any(p.startswith("missing: ") for p in verify(store))


def test_verify_notices_a_replaced_manifest_and_a_missing_publication(folder, store):
    assert verify(store) == [f"{PUBLICATION} is missing"]
    publish(folder, store, now=Clock())
    store.write(MANIFEST, b"{}")
    assert any("manifest_sha256" in p or MANIFEST in p for p in verify(store))


# -- copies under another name, and files that are not ours -------------------------


def test_a_copy_is_the_file_under_another_name_and_stays_out_of_the_publication(folder, store):
    result = publish(folder, store, now=Clock(), copies=[("report-old.md", REPORT)])
    assert result.copied == ["report-old.md"]
    assert store.read("report-old.md") == store.read(REPORT)
    assert "report-old.md" not in [r["path"] for r in read_publication(store)["files"]]
    assert verify(store) == [] and result.orphaned == []
    assert unlisted_files(store) == ["report-old.md"]  # not listed, unless the caller says to leave it alone
    assert unlisted_files(store, {"report-old.md"}) == []


def test_republishing_does_not_give_a_copy_a_new_version(folder, store):
    publish(folder, store, now=Clock(), copies=[("report-old.md", REPORT)])
    publish(folder, store, now=Clock(), copies=[("report-old.md", REPORT)])
    assert [v.id for v in store.versions("report-old.md")] == ["v1"]


def test_a_copy_follows_the_file_when_it_changes(tmp_path, store):
    first = make_folder(tmp_path / "one", {REPORT: b"one"})
    second = make_folder(tmp_path / "two", {REPORT: b"two"})
    publish(first, store, now=Clock(), copies=[("report-old.md", REPORT)])
    entry = store.stat("report-old.md")
    publish(second, store, now=Clock(), copies=[("report-old.md", REPORT)])
    assert store.read("report-old.md") == b"two"
    assert store.stat("report-old.md").id == entry.id  # the same file, so an old link shows the new version


def test_a_copy_of_a_file_the_run_did_not_publish_is_refused_before_anything_is_written(folder, store):
    with pytest.raises(PublishError, match="did not publish a file named 'missing.md'"):
        publish(folder, store, now=Clock(), copies=[("report-old.md", "missing.md")])
    assert paths(store) == []


def test_a_copy_may_not_take_the_name_of_a_published_file(folder, store):
    with pytest.raises(PublishError, match="already has a file by that name"):
        publish(folder, store, now=Clock(), copies=[(TABLE, REPORT)])
    with pytest.raises(PublishError, match="already has a file by that name"):
        publish(folder, store, now=Clock(), copies=[(PUBLICATION, REPORT)])
    assert paths(store) == []


def test_ignored_files_are_not_reported_as_left_over(folder, store):
    store.write("flyer.pdf", b"made by hand")
    store.write("other.pdf", b"someone else's")
    result = publish(folder, store, now=Clock(), ignore=["flyer.pdf"])
    assert result.orphaned == ["other.pdf"]
