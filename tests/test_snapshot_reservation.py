"""Reserving the folder of a snapshot, so the snapshot's own guide can name it: on this computer and on Google Drive."""

import json

import pytest

from flock.storage import guide, reservations
from flock.storage.base import LocationError
from flock.storage.gdrive import GDriveStorage
from flock.storage.publication import PUBLICATION, is_reserved
from tests.test_guide_publication import name_guide_location
from tests.test_storage_cli import CONFIG, project, run  # noqa: F401  (project is a fixture)
from tests.test_storage_gdrive import FakeDrive
from tests.test_storage_publication import make_folder

STATE = "reservations_file = \"../published/reservations.toml\"\n"


def keep_reservations(project):  # noqa: F811
    config = project / "config" / "reports.toml"
    config.write_text(CONFIG.replace('default = "official"\n', 'default = "official"\n' + STATE))
    return config


def link(tmp_path, name, publication):
    return make_folder(tmp_path / name, manifest_extra={"parameters": {"REPRODUCE_PUBLICATION": publication}})


def published(tmp_path):
    return sorted(p.name for p in (tmp_path / "published" / "releases").iterdir() if (p / PUBLICATION).is_file())


def reference_printed(capsys):
    return [line.split()[1] for line in capsys.readouterr().out.splitlines() if line.startswith("Publication:")][0]


def test_reservations_are_kept_by_report_and_location_and_survive_odd_names(tmp_path):
    path = tmp_path / "state.toml"
    entry = reservations.Reservation(publication='file:///a "b".json', folder="f", url="gdrive:x", reserved_at="t")
    reservations.save(path, {("novi-analysis", "drive-snapshots"): entry,
                             ("other", "drive.snapshots"): reservations.Reservation("p", "g", "u", "t", used="n")})
    assert reservations.load(path)[("novi-analysis", "drive-snapshots")] == entry
    assert reservations.load(path)[("other", "drive.snapshots")].used == "n"
    assert reservations.find(path, "novi-analysis", "elsewhere") is None and reservations.load(tmp_path / "none") == {}


def test_reserving_needs_somewhere_to_record_it(project, capsys):  # noqa: F811
    assert run(project, "reserve", "--to", "releases") == 1
    assert "set reservations_file under [storage]" in capsys.readouterr().err


def test_a_snapshot_on_this_computer_is_reserved_named_by_the_guide_and_published_into(project, capsys, tmp_path, monkeypatch):  # noqa: F811
    config = keep_reservations(project)
    times = iter(f"20261215T0000{n:02d}Z" for n in range(60))
    monkeypatch.setattr("flock.storage.locations.stamp", lambda now=None: next(times))
    assert run(project, "reserve", "--to", "releases") == 0
    reference = reference_printed(capsys)
    folder = next((tmp_path / "published" / "releases").iterdir())
    assert folder.name.startswith("demo-") and reference.endswith(f"/{folder.name}/publication.json")
    assert published(tmp_path) == []  # an empty folder is not a snapshot yet
    assert run(project, "reserve", "--to", "releases") == 0  # again: the same one
    again = capsys.readouterr().out
    assert reference in again and again.rstrip().endswith("already reserved")

    name_guide_location(config, "releases")
    assert guide.guide_publication(config, project, "demo") == reference

    assert run(project, "push", "--to", "releases", "--from", str(link(tmp_path, "run", reference))) == 0
    assert published(tmp_path) == [folder.name]  # the snapshot is in the folder the guide named
    assert "3 written" in capsys.readouterr().out
    assert json.loads(folder.joinpath(PUBLICATION).read_text())["files"]
    assert reservations.find(tmp_path / "published" / "reservations.toml", "demo", "releases").used == folder.name

    with pytest.raises(LocationError, match="no unused reservation"):  # a push used it
        guide.guide_publication(config, project, "demo")
    assert run(project, "push", "--to", "releases", "--from", str(link(tmp_path, "again", reference))) == 1
    assert f"the snapshot {folder.name} has already been published" in capsys.readouterr().err
    assert run(project, "reserve", "--to", "releases") == 0  # a new reservation for the next snapshot
    assert reference_printed(capsys) != reference


def test_a_run_whose_guide_names_no_reservation_is_published_to_a_new_folder_as_before(project, capsys, tmp_path, monkeypatch):  # noqa: F811
    keep_reservations(project)
    times = iter(f"20261215T0000{n:02d}Z" for n in range(60))
    monkeypatch.setattr("flock.storage.locations.stamp", lambda now=None: next(times))
    assert run(project, "reserve", "--to", "releases") == 0
    reference = reference_printed(capsys)
    assert run(project, "push", "--to", "releases", "--from", str(link(tmp_path, "other", "somewhere-else"))) == 0
    capsys.readouterr()
    assert len(published(tmp_path)) == 1 and reference.split("/")[-2] not in published(tmp_path)  # not the reserved folder
    assert reservations.find(tmp_path / "published" / "reservations.toml", "demo", "releases").used == ""


def test_a_guide_location_that_makes_snapshots_needs_a_reservation_first(project, tmp_path):  # noqa: F811
    config = keep_reservations(project)
    name_guide_location(config, "releases")
    with pytest.raises(LocationError, match=r"no unused reservation for its next snapshot: run `poe publications reserve --to releases`"):
        guide.guide_publication(config, project, "demo")
    plain = project / "config" / "reports.toml"
    plain.write_text(CONFIG.replace('default = "official"\n', 'default = "official"\nguide_location = "releases"\n'))
    with pytest.raises(LocationError, match="set reservations_file under \\[storage\\]"):
        guide.guide_publication(plain, project, "demo")


# -- Google Drive ----------------------------------------------------------------------------------------------------

def test_a_snapshot_on_drive_keeps_the_reserved_address_when_the_folder_is_renamed(project, capsys, tmp_path, monkeypatch):  # noqa: F811
    drive = FakeDrive()
    monkeypatch.setattr("flock.storage.gdrive.connect_client", lambda write=False: drive)
    top = drive.folder("", "snapshots")
    config = project / "config" / "reports.toml"
    config.write_text(CONFIG.replace('url = "../published/releases"', f'url = "gdrive:{top}"').replace(
        'default = "official"\n', 'default = "official"\n' + STATE))
    assert run(project, "reserve", "--to", "releases") == 0
    reference = reference_printed(capsys)
    placeholder, = [i for i in drive.items.values() if i["name"] == PUBLICATION]
    assert reference == placeholder["id"]
    reserved = [i for i in drive.items.values() if i["name"].startswith("reserved-")]
    reserved_name = reserved[0]["name"]
    assert len(reserved) == 1 and is_reserved(drive.download_bytes(reference))
    assert GDriveStorage(drive, top).subfolders() == [reserved_name]

    name_guide_location(config, "releases")
    assert guide.guide_publication(config, project, "demo") == reference

    assert run(project, "push", "--to", "releases", "--from", str(link(tmp_path, "run", reference))) == 0
    capsys.readouterr()
    assert [i["id"] for i in drive.items.values() if i["name"] == PUBLICATION] == [reference]  # the same file
    assert not is_reserved(drive.download_bytes(reference))
    folder, = GDriveStorage(drive, top).subfolders()
    assert folder.startswith("demo-") and reserved_name != folder  # renamed for the snapshot
    from flock.storage.locations import load_locations, snapshot_names
    locations, _ = load_locations(config)
    assert snapshot_names(locations["releases"], project, "demo") == [folder]


def test_a_run_that_cannot_find_its_guide_publication_says_so_without_a_traceback(project, monkeypatch, tmp_path, capsys):  # noqa: F811
    import importlib.util
    import sys
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("execute_report", Path(__file__).parent.parent / "scripts" / "execute_report.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def refuse(**kwargs):
        raise LocationError("releases has no unused reservation for its next snapshot")

    monkeypatch.setattr(module, "execute", refuse)
    monkeypatch.setattr(sys, "argv", ["execute_report.py"])
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert str(stopped.value) == "error: releases has no unused reservation for its next snapshot"
