"""Reserving the folder of a snapshot on Google Drive, and what a run that cannot find its reservation says."""

from civic_notebook_tools.storage import guide
from civic_notebook_tools.storage.base import LocationError
from civic_notebook_tools.storage.publication import PUBLICATION, is_reserved
from notebook_project.storage.gdrive import GDriveStorage
from tests.publication_helpers import CONFIG, make_folder, name_guide_location, project, run  # noqa: F401  (project is a fixture)
from tests.test_storage_gdrive import FakeDrive

STATE = "reservations_file = \"../published/reservations.toml\"\n"


def link(tmp_path, name, publication):
    return make_folder(tmp_path / name, manifest_extra={"parameters": {"REPRODUCE_PUBLICATION": publication}})


def reference_printed(capsys):
    return [line.split()[1] for line in capsys.readouterr().out.splitlines() if line.startswith("Publication:")][0]


def test_a_snapshot_on_drive_keeps_the_reserved_address_when_the_folder_is_renamed(project, capsys, tmp_path, monkeypatch):  # noqa: F811
    drive = FakeDrive()
    monkeypatch.setattr("notebook_project.storage.gdrive.connect_client", lambda write=False: drive)
    top = drive.folder("", "snapshots")
    config = project / "config" / "reports.toml"
    config.write_text(CONFIG.replace('url = "../published/releases"', f'url = "gdrive:{top}"') + "\n[storage]\n" + STATE)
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
    from civic_notebook_tools.storage.locations import load_locations, snapshot_names
    locations = load_locations(config)
    assert snapshot_names(locations["releases"], project, "demo") == [folder]


def test_a_run_that_cannot_find_its_guide_publication_says_so_without_a_traceback(project, monkeypatch, capsys):  # noqa: F811
    import sys

    from notebook_project import cli

    def refuse(*args, **kwargs):
        raise LocationError("releases has no unused reservation for its next snapshot")

    monkeypatch.setattr(cli, "execute", refuse)
    monkeypatch.setattr(sys, "argv", ["notebook-project", "--project-root", str(project), "execute"])
    assert cli.main() == 2
    assert capsys.readouterr().err == "error: releases has no unused reservation for its next snapshot\n"
