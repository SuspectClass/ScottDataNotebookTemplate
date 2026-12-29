"""The publication a guide names so readers can reproduce the report: reserved before the first push, then filled in."""

import io
import re

import pytest

from notebook_project.storage import LocalStorage, guide
from notebook_project.storage.base import LocationError
from notebook_project.storage.publication import PUBLICATION, PublishError, publish, read_publication, reserve
from tests.test_storage_cli import OFFICIAL, project, run, with_config  # noqa: F401  (project is a fixture)
from tests.test_storage_gdrive import FakeDrive
from tests.test_storage_publication import make_folder
from notebook_project.storage.gdrive import GDriveStorage


def name_guide_location(config, name):
    text = config.read_text()
    config.write_text(re.sub(r'guide_location = "[^"]*"\n', "", text).replace("[reports.demo]\n", f'[reports.demo]\nguide_location = "{name}"\n'))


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


def test_a_local_folder_needs_no_reserving_because_its_addresses_are_known(tmp_path):
    storage = LocalStorage(tmp_path / "live")
    assert reserve(storage) is None
    assert storage.stat(PUBLICATION) is None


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


def test_poe_reserve_on_a_local_folder_is_a_no_op(project, capsys, tmp_path):  # noqa: F811
    assert run(project, "reserve", "--to", "official") == 0
    out = capsys.readouterr().out
    assert "nothing to reserve" in out and "file:///" in out
    assert not (tmp_path / "published" / "official" / PUBLICATION).exists()


# -- finding the address when a run starts ---------------------------------------------------------------------------

def test_a_report_that_names_no_guide_location_has_no_guide_publication(project, tmp_path):  # noqa: F811
    assert guide.guide_publication(project / "config" / "reports.toml", tmp_path, "demo") == ""


def test_the_publication_of_a_local_location_is_its_file_url_even_before_anything_is_pushed(project, tmp_path):  # noqa: F811
    config = with_config(project, OFFICIAL)
    name_guide_location(config, "official")
    reference = guide.guide_publication(config, project, "demo")  # a relative folder is measured from the project root
    assert reference == (tmp_path / "published" / "official").resolve().as_uri() + "/publication.json"


def test_the_publication_of_a_drive_location_needs_a_reservation_first(project, monkeypatch, tmp_path, drive):  # noqa: F811
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    top = drive.folder("", "live")
    config = with_config(project, f'[locations.official]\nurl = "gdrive:{top}"\nmode = "update"\n')
    name_guide_location(config, "official")
    with pytest.raises(LocationError, match=r"no publication or reservation yet: run `poe publications reserve --to official`"):
        guide.guide_publication(config, tmp_path, "demo")
    placeholder = reserve(GDriveStorage(drive, top))
    assert guide.guide_publication(config, tmp_path, "demo") == placeholder.id


def test_a_guide_location_that_is_not_defined_is_refused(project, tmp_path):  # noqa: F811
    config = project / "config" / "reports.toml"
    name_guide_location(config, "nowhere")
    with pytest.raises(LocationError, match="'nowhere', which is not defined"):
        guide.guide_publication(config, tmp_path, "demo")


def test_a_push_warns_when_the_guide_names_another_publication(project, tmp_path):  # noqa: F811
    from notebook_project.storage import cli

    named = make_folder(tmp_path / "named", manifest_extra={"parameters": {"REPRODUCE_PUBLICATION": "1Old"}})
    unnamed = make_folder(tmp_path / "unnamed")
    offline = lambda request: io.BytesIO(b"#!/bin/sh")  # noqa: E731
    wrong = cli.reproduce_warnings(named, "", None, project, opener=offline, reference="1New")
    assert ("The report's guide tells readers to reproduce 1Old, which is not the publication just pushed (1New)"
            in wrong)
    assert not any("tells readers" in note for note in cli.reproduce_warnings(named, "", None, project, opener=offline, reference="1Old"))
    assert not any("tells readers" in note for note in cli.reproduce_warnings(unnamed, "", None, project, opener=offline, reference="1New"))
