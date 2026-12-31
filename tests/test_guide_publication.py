"""A guide's publication on Google Drive, reserved before the first push and then filled in."""
import pytest

from civic_notebook_tools.storage import guide
from civic_notebook_tools.storage.base import LocationError
from civic_notebook_tools.storage.publication import PUBLICATION, PublishError, publish, read_publication, reserve
from notebook_project.storage.gdrive import GDriveStorage
from tests.publication_helpers import make_folder, name_guide_location, project, run, with_config  # noqa: F401  (project is a fixture)
from tests.test_storage_gdrive import FakeDrive


@pytest.fixture
def drive():
    return FakeDrive()


def test_reserving_on_drive_makes_one_empty_publication_whose_id_the_first_push_keeps(tmp_path, drive):
    top = drive.folder("", "live")
    storage = GDriveStorage(drive, top)
    placeholder = reserve(storage)
    assert placeholder is not None and reserve(storage).id == placeholder.id  # asking again changes nothing
    with pytest.raises(PublishError, match="Nothing has been published here yet"):
        read_publication(storage)

    publish(make_folder(tmp_path / "run"), storage, git_remote="x")
    assert storage.stat(PUBLICATION).id == placeholder.id  # the address the guide named is the publication
    assert read_publication(storage)["files"]
    assert reserve(storage).id == placeholder.id and read_publication(storage)["files"]  # reserving never undoes it


def test_poe_reserve_says_what_it_did_and_leaves_a_publication_alone(project, monkeypatch, capsys, drive):  # noqa: F811
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    target = f"gdrive:{drive.folder('', 'live')}"
    assert run(project, "reserve", "--to", target) == 0
    out = capsys.readouterr().out
    assert "Result:" in out and out.rstrip().endswith("reserved")
    reference = [line.split()[1] for line in out.splitlines() if line.startswith("Publication:")][0]
    assert run(project, "reserve", "--to", target) == 0
    again = capsys.readouterr().out
    assert f"Publication:  {reference}" in again and again.rstrip().endswith("already reserved")
    assert run(project, "push", "--to", target) == 0
    capsys.readouterr()
    assert run(project, "reserve", "--to", target) == 0
    last = capsys.readouterr().out
    assert f"Publication:  {reference}" in last and last.rstrip().endswith("already published")


def test_the_publication_of_a_drive_location_needs_a_reservation_first(project, monkeypatch, tmp_path, drive):  # noqa: F811
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    top = drive.folder("", "live")
    config = with_config(project, f'[locations.official]\nurl = "gdrive:{top}"\nmode = "update"\n')
    name_guide_location(config, "official")
    with pytest.raises(LocationError, match=r"no publication or reservation yet: run `poe publications reserve --to official`"):
        guide.guide_publication(config, tmp_path, "demo")
    placeholder = reserve(GDriveStorage(drive, top))
    assert guide.guide_publication(config, tmp_path, "demo") == placeholder.id
