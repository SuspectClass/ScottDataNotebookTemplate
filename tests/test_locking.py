"""`poe publications lock`, `unlock` and the note `verify` makes about files that are not locked (storage/locking.py)."""
import pytest

from notebook_project.storage import StorageError
from notebook_project.storage.gdrive import GDriveStorage
from notebook_project.storage.locking import can_lock, set_locks, unlocked
from notebook_project.storage.local import LocalStorage
from tests.test_storage_cli import project, run  # noqa: F401  (a fixture)
from tests.test_storage_gdrive import drive  # noqa: F401  (a fixture)
from tests.test_storage_publication import Clock, make_folder
from notebook_project.storage.publication import publish as publish_to


@pytest.fixture
def published(drive, tmp_path):  # noqa: F811
    root = drive.folder("", "published")
    storage = GDriveStorage(drive, root)
    exports = make_folder(tmp_path / "exports")
    publish_to(exports, storage, now=Clock())
    return drive, storage


def test_every_published_file_is_locked_after_a_publish_and_one_changed_outside_shows_as_unlocked(published):
    fake, storage = published
    assert unlocked(storage) == []
    fake.set_lock(storage.stat("manifest.json").id, False)
    assert unlocked(storage) == ["manifest.json"]


def test_lock_locks_the_files_a_push_left_alone_and_says_how_many_changed(published):
    fake, storage = published
    for entry in storage.entries():
        fake.set_lock(entry.id, False)  # as files published before locking existed
    changed = set_locks(storage, True)
    assert "publication.json" in changed and "manifest.json" in changed and len(changed) == len(storage.entries())
    assert unlocked(storage) == [] and set_locks(storage, True) == []  # a second time changes nothing


def test_unlock_opens_every_file_and_a_later_write_locks_it_again(published):
    fake, storage = published
    assert len(set_locks(storage, False)) == len(storage.entries()) and len(unlocked(storage)) == len(storage.entries())
    storage.write("manifest.json", b"{}")
    assert "manifest.json" not in unlocked(storage)


def test_a_place_that_cannot_lock_has_nothing_to_report_and_refuses_the_command(tmp_path):
    local = LocalStorage(tmp_path / "out")
    assert not can_lock(local) and unlocked(local) == []
    with pytest.raises(StorageError, match="cannot lock"):
        set_locks(local, True)


def test_nothing_published_yet_is_an_error_not_an_empty_success(drive):  # noqa: F811
    with pytest.raises(StorageError, match="Nothing has been published"):
        set_locks(GDriveStorage(drive, drive.folder("", "empty")), True)


def test_the_commands_unlock_then_verify_names_the_unlocked_files_and_lock_puts_them_right(project, monkeypatch, capsys, drive):  # noqa: F811
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    target = f"gdrive:{drive.folder('', 'official')}"
    assert run(project, "push", "--to", target) == 0
    assert run(project, "verify", "--at", target) == 0 and "not locked" not in capsys.readouterr().out
    assert run(project, "unlock", "--at", target) == 0
    said = capsys.readouterr().out
    assert "Unlocked " in said and "already" not in said  # every file changed: there is no "rest" to mention
    assert run(project, "unlock", "--at", target) == 0
    assert "was already unlocked" in capsys.readouterr().out
    assert run(project, "verify", "--at", target) == 0  # not a failure: the files still match their publication
    note = capsys.readouterr().out
    assert "not locked against edits:" in note and "manifest.json" in note and "poe publications lock --at" in note
    assert run(project, "lock", "--at", target) == 0
    assert "Locked " in capsys.readouterr().out
    drive.set_lock(GDriveStorage(drive, target.removeprefix("gdrive:")).stat("manifest.json").id, False)
    assert run(project, "lock", "--at", target) == 0
    said = capsys.readouterr().out
    assert "Locked 1 file(s)" in said and "already were" in said
    assert run(project, "verify", "--at", target) == 0 and "not locked" not in capsys.readouterr().out


def test_lock_unlock_and_verify_cover_a_locations_copies(published):
    fake, storage = published
    storage.write("old-name.md", b"a copy")
    assert unlocked(storage, ["old-name.md"]) == []  # a write locks it like any other file
    assert "old-name.md" in set_locks(storage, False, ["old-name.md", "never-written.md"])
    assert "old-name.md" in unlocked(storage, ["old-name.md"]) and "old-name.md" not in unlocked(storage)
    assert "old-name.md" in set_locks(storage, True, ["old-name.md"])
