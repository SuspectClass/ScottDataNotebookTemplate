"""A Drive folder as storage (read and write), against an in-memory stand-in for the Drive API."""

import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from civic_notebook_tools.storage import LocalStorage, NotFound, StorageError, publish
from civic_notebook_tools.storage.base import md5_hex, sha256_hex
from civic_notebook_tools.storage import local
from notebook_project.storage.gdrive import FOLDER_CONTENT_TYPE, GDriveStorage, LOCK_REASON, parse_url
from civic_notebook_tools.storage.locations import Location, LocationError, open_for_pull, open_for_push, snapshot_names
from civic_notebook_tools.storage.publication import history, publish as publish_to, read_publication, rollback, verify
from civic_notebook_tools.storage.pull import pull
from tests.publication_helpers import project, run  # noqa: F401  (project is a fixture)
from tests.publication_helpers import REPORT, TABLE, Clock, make_folder


class FakeDrive:
    """Just enough of Drive: folders, files that keep their id and gain a revision on each update."""

    def __init__(self):
        self.items: dict[str, dict] = {}
        self.parents: dict[str, str] = {}
        self.revisions: dict[str, list[tuple[dict, bytes]]] = {}
        self.calls = 0
        self.issued = 0

    def _new_id(self) -> str:
        self.issued += 1
        return f"id{self.issued}"

    def folder(self, parent: str, name: str) -> str:
        identifier = self._new_id()
        self.items[identifier] = {"id": identifier, "name": name, "mimeType": FOLDER_CONTENT_TYPE}
        self.parents[identifier] = parent
        return identifier

    def file(self, parent: str, name: str, data: bytes, mime: str = "application/octet-stream",
             keep: bool = False) -> str:
        identifier = self._new_id()
        self.items[identifier] = {"id": identifier, "name": name, "mimeType": mime}
        self.parents[identifier] = parent
        self.revisions[identifier] = []
        self.update(identifier, data, keep=keep)
        return identifier

    def update(self, identifier: str, data: bytes, *, keep: bool = False) -> None:
        history = self.revisions[identifier]
        revision = {"id": f"r{len(history) + 1}", "modifiedTime": f"2026-11-28T12:{len(history):02d}:00.000Z",
                    "size": str(len(data)), "md5Checksum": hashlib.md5(data).hexdigest(), "keepForever": keep}
        history.append((revision, data))
        if self.items[identifier]["mimeType"].startswith("application/vnd.google-apps."):
            return  # a native Google document reports neither a size nor an md5
        self.items[identifier].update(size=str(len(data)), md5Checksum=revision["md5Checksum"],
                                      sha256Checksum=hashlib.sha256(data).hexdigest(), headRevisionId=revision["id"])

    # -- the DriveApi the storage uses --------------------------------------------

    def list_children(self, folder_id):
        self.calls += 1
        return [dict(item) for ident, item in self.items.items() if self.parents[ident] == folder_id]

    def download_bytes(self, file_id):
        return self.revisions[file_id][-1][1]

    def list_revisions(self, file_id):
        return [dict(revision) for revision, _ in self.revisions[file_id]]

    def download_revision_bytes(self, file_id, revision_id):
        for revision, data in self.revisions[file_id]:
            if revision["id"] == revision_id:
                return data
        raise NotFound(f"no revision {revision_id}")

    def create_folder(self, parent_id, name):
        return dict(self.items[self.folder(parent_id, name)])

    def create_file(self, parent_id, name, data, *, keep=False):
        return dict(self.items[self.file(parent_id, name, data, keep=keep)])

    def update_file(self, file_id, name, data, *, keep=False):
        if self.is_locked(file_id):
            raise StorageError(f"Drive refused the request for file {file_id}: the file is locked")  # as Drive does
        self.update(file_id, data, keep=keep)
        return dict(self.items[file_id])

    def is_locked(self, file_id):
        return any(r.get("readOnly") for r in self.items[file_id].get("contentRestrictions", []))

    def set_lock(self, file_id, locked, reason=""):
        self.items[file_id]["contentRestrictions"] = [{"readOnly": locked, **({"reason": reason} if reason else {})}]
        return dict(self.items[file_id])

    def rename(self, file_id, name):
        self.items[file_id]["name"] = name

    def keep_revision(self, file_id, revision_id):
        for revision, _ in self.revisions[file_id]:
            if revision["id"] == revision_id:
                revision["keepForever"] = True

    def trash(self, file_id):
        if self.is_locked(file_id):
            raise StorageError(f"Drive refused the request for file {file_id}: the file is locked")  # assumed, to be safe
        del self.items[file_id], self.parents[file_id]


@pytest.fixture
def drive():
    return FakeDrive()


@pytest.fixture
def root(drive):
    folder = drive.folder("", "published")
    drive.file(folder, "report.md", b"v1")
    tables = drive.folder(folder, "tables")
    drive.file(tables, "a.tsv", b"a\t1\n")
    drive.file(folder, "notes", b"a Google doc", mime="application/vnd.google-apps.document")
    return folder


def test_entries_are_found_through_folders_with_ids_hashes_and_the_head_revision(drive, root):
    storage = GDriveStorage(drive, root)
    found = {entry.path: entry for entry in storage.entries()}
    assert sorted(found) == ["notes", "report.md", "tables/a.tsv"]
    table = found["tables/a.tsv"]
    assert table.size == 4 and table.hashes == {
        "sha256": sha256_hex(b"a\t1\n"), "md5": md5_hex(b"a\t1\n")} and table.version == "r1" and table.id
    assert found["notes"].hashes == {}  # a native Google document has no md5
    assert [e.path for e in storage.entries("tables")] == ["tables/a.tsv"]
    assert [e.path for e in storage.entries("tab")] == []  # a prefix is a folder, not a string prefix


def test_stat_and_read_the_head_and_an_old_revision(drive, root):
    storage = GDriveStorage(drive, root)
    identifier = storage.stat("report.md").id
    drive.update(identifier, b"v2", keep=True)
    assert storage.read("report.md") == b"v2"
    assert storage.read("report.md", "r1") == b"v1"
    assert storage.stat("report.md").version == "r2" and storage.stat("report.md").id == identifier
    assert storage.stat("missing.md") is None and storage.stat("tables") is None  # a folder is not a file
    assert storage.stat("report.md").matches(b"v2") and not storage.stat("report.md").matches(b"v1")


def test_versions_are_oldest_first_and_show_what_is_pinned(drive, root):
    storage = GDriveStorage(drive, root)
    drive.update(storage.stat("report.md").id, b"v22", keep=True)
    history = storage.versions("report.md")
    assert [(v.id, v.size, v.pinned) for v in history] == [("r1", 2, False), ("r2", 3, True)]
    assert history[1].hashes == {"md5": md5_hex(b"v22")}


def test_what_cannot_be_read_is_an_error_not_bad_data(drive, root):
    storage = GDriveStorage(drive, root)
    with pytest.raises(NotFound):
        storage.read("nothing.txt")
    with pytest.raises(NotFound):
        storage.read("tables")
    with pytest.raises(NotFound):
        storage.read("report.md/inside")
    with pytest.raises(StorageError, match="Google document"):
        storage.read("notes")


def test_two_items_with_one_name_are_refused(drive, root):
    drive.file(root, "report.md", b"duplicate")
    with pytest.raises(StorageError, match="2 items named 'report.md'"):
        GDriveStorage(drive, root).read("report.md")


def test_names_that_cannot_be_paths_are_ignored(drive, root):
    drive.file(root, "a/b", b"x")
    drive.file(root, ".versions", b"x")
    assert [e.path for e in GDriveStorage(drive, root).entries()] == ["notes", "report.md", "tables/a.tsv"]


def test_writing_makes_folders_and_files_and_updates_in_place(drive, root):
    storage = GDriveStorage(drive, root)
    created = storage.write("deep/er/x.txt", b"one")
    assert created.size == 3 and created.version == "r1" and created.hashes == {"sha256": sha256_hex(b"one"), "md5": md5_hex(b"one")}
    assert storage.read("deep/er/x.txt") == b"one"
    updated = storage.write("deep/er/x.txt", b"two", pin=True)
    assert updated.id == created.id and updated.version == "r2"
    assert [(v.id, v.pinned) for v in storage.versions("deep/er/x.txt")] == [("r1", False), ("r2", True)]
    storage.write("deep/er/y.txt", b"y")
    assert sum(1 for item in drive.items.values() if item["name"] == "deep") == 1  # the folder is reused
    assert [e.path for e in storage.entries("deep")] == ["deep/er/x.txt", "deep/er/y.txt"]


def test_writing_what_cannot_be_written_is_refused(drive, root):
    storage = GDriveStorage(drive, root)
    for path, message in (("tables", "is a folder"), ("report.md/inside", "not a folder"),
                          ("notes", "Google document"), ("a/b/../c", "Invalid storage path")):
        with pytest.raises(StorageError, match=message):
            storage.write(path, b"x")
    drive.file(root, "dup", b"1")
    drive.file(root, "dup", b"2")
    with pytest.raises(StorageError, match="2 items named 'dup'"):
        storage.write("dup", b"3")
    assert storage.read("report.md") == b"v1"


def test_pin_keeps_an_old_revision_and_names_a_missing_one(drive, root):
    storage = GDriveStorage(drive, root)
    storage.write("report.md", b"v2")
    storage.pin("report.md", "r1")
    assert [v.pinned for v in storage.versions("report.md")] == [True, False]
    with pytest.raises(NotFound):
        storage.pin("report.md", "r9")
    with pytest.raises(NotFound):
        storage.pin("tables", "r1")


def test_restore_writes_the_old_content_as_a_new_pinned_head(drive, root):
    storage = GDriveStorage(drive, root)
    storage.write("report.md", b"v2")
    restored = storage.restore("report.md", "r1")
    assert storage.read("report.md") == b"v1" and restored.version == "r3"
    assert [v.pinned for v in storage.versions("report.md")] == [False, False, True]


def test_delete_removes_a_file_and_refuses_a_folder_or_a_missing_one(drive, root):
    storage = GDriveStorage(drive, root)
    storage.delete("report.md")
    assert storage.stat("report.md") is None
    with pytest.raises(NotFound):
        storage.delete("report.md")
    with pytest.raises(StorageError, match="is a folder"):
        storage.delete("tables")
    assert storage.stat("tables/a.tsv") is not None


def test_a_new_folder_is_made_once(drive, root):
    storage = GDriveStorage(drive, root)
    child = storage.make_child("demo-1")
    child.write("x", b"1")
    assert storage.subfolders() == ["demo-1", "tables"] and storage.read("demo-1/x") == b"1"
    with pytest.raises(StorageError, match="already there"):
        storage.make_child("demo-1")


def revision_counts(drive: FakeDrive) -> dict[str, int]:
    return {drive.items[i]["name"]: len(history) for i, history in drive.revisions.items()}


def test_publishing_to_drive_creates_no_revisions_for_unchanged_files_and_can_roll_back(tmp_path, drive):
    top = drive.folder("", "official")
    storage = GDriveStorage(drive, top)
    source = tmp_path / "source"
    make_folder(source)
    first = publish_to(source, storage, now=Clock())
    assert sorted(first.written) == ["manifest.json", REPORT, TABLE] and first.changed
    assert set(revision_counts(drive).values()) == {1}
    assert all(v.pinned for path in (REPORT, TABLE, "publication.json") for v in storage.versions(path))

    again = publish_to(source, storage, now=Clock())
    assert again.written == [] and not again.changed
    assert set(revision_counts(drive).values()) == {1}  # nothing was re-uploaded

    make_folder(source, {REPORT: b"report 2", TABLE: b"a\t1\n"})
    second = publish_to(source, storage, now=Clock())
    assert sorted(second.written) == ["manifest.json", REPORT] and second.unchanged == [TABLE]
    assert [row["files"] for row in history(storage)] == [3, 3]
    assert verify(storage) == []

    undone = rollback(storage, "r1", now=Clock())
    assert undone.restored == ["manifest.json", REPORT] and storage.read(REPORT) == b"report"
    assert read_publication(storage)["restored_from"]["version"] == "r1" and verify(storage) == []
    pull(storage, tmp_path / "pulled")
    assert (tmp_path / "pulled" / REPORT).read_bytes() == b"report"


def test_a_reserved_place_is_not_a_version_of_the_publication(tmp_path, drive):
    from civic_notebook_tools.storage.publication import reserve, resolve_version

    storage = GDriveStorage(drive, drive.folder("", "official"))
    assert reserve(storage) is not None and history(storage) == []
    source = tmp_path / "source"
    make_folder(source)
    publish_to(source, storage, now=Clock())
    assert len(history(storage)) == 1  # the placeholder before it is skipped, not an error
    assert resolve_version(storage, history(storage)[0]["version"]) == history(storage)[0]["version"]
    assert resolve_version(storage, "20") == history(storage)[0]["version"]


def mirror(source: Path, drive: FakeDrive, parent: str) -> None:
    """Copy a local folder (what `publish` wrote, minus its history) into the fake Drive."""
    for path in sorted(source.rglob("*")):
        if path.is_file() and ".versions" not in path.parts:
            folder = parent
            for part in path.relative_to(source).parts[:-1]:
                existing = [i for i, item in drive.items.items() if drive.parents[i] == folder and item["name"] == part]
                folder = existing[0] if existing else drive.folder(folder, part)
            drive.file(folder, path.name, path.read_bytes())


def test_a_publication_pulls_from_drive_and_is_checked_against_its_sha256(tmp_path, drive):
    published = tmp_path / "published"
    source = make_folder(tmp_path / "source")
    publish(source, LocalStorage(published, clock=Clock()))
    top = drive.folder("", "official")
    mirror(published, drive, top)

    result = pull(GDriveStorage(drive, top), tmp_path / "pulled")
    assert result.files == 3
    assert (tmp_path / "pulled" / REPORT).read_bytes() == (source / REPORT).read_bytes()
    assert (tmp_path / "pulled" / "publication.json").is_file()

    drive.update([i for i, item in drive.items.items() if item["name"] == "report.md"][0], b"tampered")
    with pytest.raises(StorageError, match="content differs from the publication"):
        pull(GDriveStorage(drive, top), tmp_path / "again")
    assert not (tmp_path / "again").exists()


def test_drive_locations(monkeypatch, tmp_path, drive):
    top = drive.folder("", "releases")
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    update = Location("gdrive:" + top, "update")
    with pytest.raises(LocationError, match="Nothing has been published"):
        open_for_pull(update, tmp_path, "demo")
    new = Location("gdrive:" + top, "new")
    with pytest.raises(LocationError, match="No publications of demo"):
        open_for_pull(new, tmp_path, "demo")

    for stamp in ("20261128T120000Z", "20261129T120000Z", "20261130T120000Z"):
        folder = drive.folder(top, f"demo-{stamp}")
        if stamp != "20261130T120000Z":  # the newest one is not finished: no publication.json
            drive.file(folder, "publication.json", json.dumps({"stamp": stamp}).encode())
    storage, label = open_for_pull(new, tmp_path, "demo")
    assert label.endswith("/demo-20261129T120000Z") and json.loads(storage.read("publication.json")) == {
        "stamp": "20261129T120000Z"}
    storage, label = open_for_push(update, tmp_path, "demo")
    assert label == f"Google Drive folder {top}" and storage.folder_id == top
    storage, label = open_for_push(new, tmp_path, "demo", datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc))
    assert label.endswith("/demo-20261201T083000Z") and "demo-20261201T083000Z" in GDriveStorage(drive, top).subfolders()


def test_drive_snapshots_are_listed_newest_first_and_opened_by_name(monkeypatch, tmp_path, drive):
    top = drive.folder("", "releases")
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    for stamp in ("20261128T120000Z", "20261129T120000Z", "20261130T120000Z"):
        folder = drive.folder(top, f"demo-{stamp}")
        if stamp != "20261130T120000Z":  # the newest one is not finished: no publication.json
            drive.file(folder, "publication.json", json.dumps({"stamp": stamp}).encode())
    new = Location("gdrive:" + top, "new")
    assert snapshot_names(new, tmp_path, "demo") == ["demo-20261129T120000Z", "demo-20261128T120000Z"]
    storage, label = open_for_pull(new, tmp_path, "demo", snapshot="demo-20261128T120000Z")
    assert label.endswith("/demo-20261128T120000Z") and json.loads(storage.read("publication.json")) == {
        "stamp": "20261128T120000Z"}
    with pytest.raises(LocationError, match="No snapshot 'demo-20261130T120000Z'"):
        open_for_pull(new, tmp_path, "demo", snapshot="demo-20261130T120000Z")
    with pytest.raises(LocationError, match="not snapshots"):
        snapshot_names(Location("gdrive:" + top, "update"), tmp_path, "demo")


def test_each_host_parses_only_its_own_urls():
    assert parse_url("gdrive:1AbC_d-9") == "1AbC_d-9"
    assert parse_url("https://drive.google.com/drive/folders/1AbC_d-9?usp=sharing") == "1AbC_d-9"
    assert parse_url("https://drive.google.com/drive/u/0/folders/1AbC_d-9") == "1AbC_d-9"
    assert parse_url("../published/official") is None and parse_url("s3://bucket/path") is None
    assert local.parse_url("../published/official") == "../published/official"
    assert local.parse_url("path:/srv/published") == "/srv/published" and local.parse_url("/srv/published") == "/srv/published"
    assert local.parse_url("gdrive:1AbC_d-9") is None and local.parse_url("s3://bucket/path") is None


def test_poe_pull_reads_a_drive_location(project, monkeypatch, capsys, tmp_path, drive):  # noqa: F811
    run(project, "push")  # a local publication to mirror into the fake Drive
    top = drive.folder("", "official")
    mirror(tmp_path / "published" / "official", drive, top)
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    capsys.readouterr()
    assert run(project, "pull", "--from", f"gdrive:{top}", "--to", str(tmp_path / "pulled")) == 0
    out = capsys.readouterr().out
    assert "Google Drive folder" in out and "every file matched its published hash" in out
    assert (tmp_path / "pulled" / TABLE).is_file()


def test_poe_push_versions_verify_and_rollback_work_on_a_drive_location(project, monkeypatch, capsys, drive):  # noqa: F811
    asked = []
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: asked.append(write) or drive)
    top = drive.folder("", "official")
    target = f"gdrive:{top}"
    assert run(project, "push", "--to", target) == 0
    assert "Location:  Google Drive folder" in capsys.readouterr().out
    assert run(project, "push", "--to", target) == 0
    assert "0 written" in capsys.readouterr().out
    assert run(project, "verify", "--at", target) == 0
    assert run(project, "list", "--at", target) == 0
    assert run(project, "rollback", "r1", "--at", target) == 0
    assert asked == [True, True, False, False, True]  # only push and rollback ask for write access


class Request:
    def __init__(self, result=None, error=None):
        self.result, self.error = result, error

    def execute(self):
        if self.error:
            raise self.error
        return self.result


class FakeService:
    """Records the calls the Drive client would make and answers from a script."""

    def __init__(self, pages=(), error=None, media=b""):
        self.pages, self.error, self.media, self.calls = list(pages), error, media, []

    def files(self):
        return self

    def revisions(self):
        return self

    def list(self, **kwargs):
        self.calls.append(kwargs)
        return Request(self.pages.pop(0), self.error)

    def get_media(self, **kwargs):
        self.calls.append(kwargs)
        return Request(self.media, self.error)


def test_the_google_adapter_follows_pages_and_asks_for_the_fields_it_needs():
    pytest.importorskip("googleapiclient")
    from notebook_project.storage.gdrive_google import GDriveClient

    service = FakeService(pages=[{"files": [{"id": "a"}], "nextPageToken": "t"}, {"files": [{"id": "b"}]}])
    assert GDriveClient(service).list_children("folder-1_x") == [{"id": "a"}, {"id": "b"}]
    assert service.calls[0]["q"] == "'folder-1_x' in parents and trashed = false"
    assert service.calls[1]["pageToken"] == "t" and "md5Checksum" in service.calls[0]["fields"]
    assert service.calls[0]["supportsAllDrives"] is True
    revisions = FakeService(pages=[{"revisions": [{"id": "r1"}], "nextPageToken": "n"}, {"revisions": [{"id": "r2"}]}])
    assert [r["id"] for r in GDriveClient(revisions).list_revisions("f")] == ["r1", "r2"]
    assert GDriveClient(FakeService(media=b"bytes")).download_bytes("f") == b"bytes"


def test_the_google_adapter_refuses_a_folder_id_that_could_alter_the_query():
    pytest.importorskip("googleapiclient")
    from notebook_project.storage.gdrive_google import GDriveClient

    with pytest.raises(StorageError, match="Not a Drive folder id"):
        GDriveClient(FakeService()).list_children("x' or 'y' in parents or 'z")


def test_the_google_adapter_turns_http_errors_into_storage_errors():
    pytest.importorskip("googleapiclient")
    import httplib2
    from googleapiclient.errors import HttpError

    from notebook_project.storage.gdrive_google import GDriveClient

    missing = HttpError(httplib2.Response({"status": 404}), b"gone")
    with pytest.raises(NotFound):
        GDriveClient(FakeService(error=missing)).download_revision_bytes("f", "r9")
    denied = HttpError(httplib2.Response({"status": 403}), b"no")
    with pytest.raises(StorageError, match="Drive refused"):
        GDriveClient(FakeService(error=denied)).download_bytes("f")


def test_not_being_signed_in_says_how_to_sign_in(tmp_path):
    pytest.importorskip("googleapiclient")
    from civic_notebook_tools.storage.base import StorageAuthError
    from notebook_project.storage.gdrive_google import credentials, login

    with pytest.raises(StorageAuthError, match="poe gdrive-login"):
        credentials(tmp_path / "no_token.json")
    with pytest.raises(StorageAuthError, match="Desktop app") as error:
        login(tmp_path / "no_client.json", tmp_path / "token.json")
    assert "Google Drive API" in str(error.value) and "github.com/" in str(error.value)


def test_missing_google_libraries_say_how_to_install_them(monkeypatch):
    from notebook_project.storage import gdrive_google
    from civic_notebook_tools.storage.base import StorageAuthError

    monkeypatch.setitem(sys.modules, "googleapiclient", None)  # an import of None raises ImportError
    with pytest.raises(StorageAuthError, match="poetry install --with storage.*github.com/"):
        gdrive_google._libraries()


def test_print_token_prints_only_the_access_token_or_says_to_sign_in(monkeypatch, capsys):
    pytest.importorskip("googleapiclient")
    from types import SimpleNamespace

    from notebook_project.storage import gdrive_google
    from civic_notebook_tools.storage.base import StorageAuthError

    monkeypatch.setattr(gdrive_google, "credentials", lambda *args, **kwargs: SimpleNamespace(token="ya29.test"))
    assert gdrive_google.main(["--print-token"]) == 0
    assert capsys.readouterr().out == "ya29.test\n"

    def not_signed_in(*args, **kwargs):
        raise StorageAuthError("Not signed in to Google Drive: run `poetry run poe gdrive-login`")

    monkeypatch.setattr(gdrive_google, "credentials", not_signed_in)
    assert gdrive_google.main(["--print-token"]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "gdrive-login" in captured.err


def test_the_google_adapter_uploads_updates_pins_and_trashes():
    pytest.importorskip("googleapiclient")
    from notebook_project.storage.gdrive_google import GDriveClient

    class Writer(FakeService):
        def create(self, **kwargs):
            self.calls.append(("create", kwargs))
            return Request({"id": "new", "name": kwargs["body"]["name"]})

        def update(self, **kwargs):
            self.calls.append(("update", kwargs))
            return Request({"id": kwargs["fileId"]})

    service = Writer()
    api = GDriveClient(service)
    assert api.create_folder("parent_1", "tables")["id"] == "new"
    assert api.create_file("parent_1", "a.tsv", b"a\t1\n", keep=True)["name"] == "a.tsv"
    assert api.update_file("file9", "a.tsv", b"new", keep=False)["id"] == "file9"
    api.keep_revision("file9", "r2")
    api.trash("file9")
    (_, folder), (_, created), (_, updated), (_, kept), (_, trashed) = service.calls
    assert folder["body"] == {"name": "tables", "mimeType": FOLDER_CONTENT_TYPE, "parents": ["parent_1"]}
    assert created["body"] == {"name": "a.tsv", "parents": ["parent_1"]} and created["keepRevisionForever"] is True
    assert created["media_body"].getbytes(0, 99) == b"a\t1\n"
    assert updated["fileId"] == "file9" and updated["keepRevisionForever"] is False
    assert updated["media_body"].mimetype() == created["media_body"].mimetype() == "text/tab-separated-values"
    assert kept["body"] == {"keepForever": True} and kept["revisionId"] == "r2"
    assert trashed["body"] == {"trashed": True}
    for call in (folder, created, updated, trashed):
        assert call["supportsAllDrives"] is True
    with pytest.raises(StorageError, match="Not a Drive folder id"):
        api.create_file("x' or '", "a", b"")


def test_publishing_needs_a_sign_in_made_with_write_access(tmp_path):
    pytest.importorskip("googleapiclient")
    from google.oauth2.credentials import Credentials

    from civic_notebook_tools.storage.base import StorageAuthError
    from notebook_project.storage.gdrive_google import READ_SCOPES, WRITE_SCOPES, credentials

    def sign_in(scopes):
        token = tmp_path / "token.json"
        token.write_text(Credentials(token="t", refresh_token="r", client_id="c", client_secret="s",
                                     token_uri="https://example.org/token", scopes=scopes,
                                     expiry=datetime(2099, 1, 1)).to_json())
        return token

    assert credentials(sign_in(WRITE_SCOPES), write=True).scopes == WRITE_SCOPES
    assert credentials(sign_in(READ_SCOPES)).scopes == READ_SCOPES
    with pytest.raises(StorageAuthError, match="gdrive-login --write"):
        credentials(sign_in(READ_SCOPES), write=True)


def test_the_reproduce_line_names_a_drive_file_by_its_id_alone():
    storage = GDriveStorage(object(), "folder")  # type: ignore[arg-type]
    assert storage.reference("1AbC") == "1AbC"
    assert storage.download_url("{id}") == "https://drive.usercontent.google.com/download?id={id}&export=download&confirm=t"


# -- published files are locked against accidental edits -------------------------------------------

def test_a_written_file_is_locked_with_a_reason_and_a_rewrite_unlocks_updates_and_locks_again(drive, root):
    storage = GDriveStorage(drive, root)
    first = storage.write("new.md", b"one")
    assert drive.is_locked(first.id) and drive.items[first.id]["contentRestrictions"][0]["reason"] == LOCK_REASON
    second = storage.write("new.md", b"two")  # Drive would refuse this update of a locked file
    assert second.id == first.id and storage.read("new.md") == b"two" and storage.read("new.md", "r1") == b"one"
    assert drive.is_locked(first.id)


def test_a_file_that_was_there_before_and_unlocked_is_locked_by_the_next_write(drive, root):
    storage = GDriveStorage(drive, root)
    identifier = storage.stat("report.md").id
    assert not drive.is_locked(identifier)
    storage.write("report.md", b"v2")
    assert drive.is_locked(identifier)


def test_a_failed_update_puts_the_lock_back(drive, root, monkeypatch):
    storage = GDriveStorage(drive, root)
    storage.write("new.md", b"one")
    identifier = storage.stat("new.md").id

    def refuse(*args, **kwargs):
        raise StorageError("Drive refused the request for file: quota")

    monkeypatch.setattr(drive, "update_file", refuse)
    with pytest.raises(StorageError, match="quota"):
        storage.write("new.md", b"two")
    assert drive.is_locked(identifier) and storage.read("new.md") == b"one"


def test_a_file_that_cannot_be_locked_stops_the_publish_and_says_how_to_turn_locking_off(drive, root, monkeypatch):
    storage = GDriveStorage(drive, root)

    def refuse(file_id, locked, reason=""):
        raise StorageError("Drive refused the request for file: not allowed on this account")

    monkeypatch.setattr(drive, "set_lock", refuse)
    with pytest.raises(StorageError, match=r"new\.md was written but could not be locked.*`lock = false`"):
        storage.write("new.md", b"one")


def test_a_location_with_lock_false_writes_files_that_stay_unlocked(drive, root, tmp_path, monkeypatch):
    from civic_notebook_tools.storage.locations import load_locations, open_for_push

    top = drive.folder("", "official")
    config = tmp_path / "reports.toml"
    config.write_text(f'[locations.open]\nurl = "gdrive:{top}"\nlock = false\n[locations.shut]\nurl = "gdrive:{top}"\n')
    locations = load_locations(config)
    assert locations["open"].lock is False and locations["shut"].lock is True
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    storage, _ = open_for_push(locations["open"], tmp_path, "demo")
    assert not drive.is_locked(storage.write("a.md", b"x").id)
    storage, _ = open_for_push(locations["shut"], tmp_path, "demo")
    assert drive.is_locked(storage.write("b.md", b"x").id)


def test_lock_must_be_true_or_false(tmp_path):
    from civic_notebook_tools.storage.locations import load_locations

    config = tmp_path / "reports.toml"
    config.write_text('[locations.x]\nurl = "gdrive:abc"\nlock = "no"\n')
    with pytest.raises(LocationError, match="lock must be true or false"):
        load_locations(config)


def test_restore_and_delete_work_on_a_locked_file(drive, root):
    storage = GDriveStorage(drive, root)
    storage.write("new.md", b"one")
    storage.write("new.md", b"two")
    identifier = storage.stat("new.md").id
    storage.restore("new.md", "r1")  # what a rollback does
    assert storage.read("new.md") == b"one" and drive.is_locked(identifier)
    storage.delete("new.md")
    assert storage.stat("new.md") is None
