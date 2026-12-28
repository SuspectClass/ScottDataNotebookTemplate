"""The `Link:` line a command prints for the folder it published to (storage/links.py, written for this project)."""
from deportation.storage.base import Storage
from deportation.storage.gdrive import GDriveStorage
from deportation.storage.links import folder_link
from deportation.storage.local import LocalStorage
from tests.test_storage_cli import run
from tests.test_storage_cli import project  # noqa: F401  (a fixture)


def test_a_folder_gets_a_file_url_drive_gets_a_folder_url_and_an_unregistered_place_none(tmp_path):
    assert folder_link(LocalStorage(tmp_path / "out folder")) == (tmp_path / "out folder").resolve().as_uri()
    assert folder_link(GDriveStorage(None, "abc_-123")) == "https://drive.google.com/drive/folders/abc_-123"

    class Elsewhere(Storage):  # a future place that has not registered a link
        entries = read = write = delete = lambda self, *args, **kwargs: None

    assert folder_link(Elsewhere()) is None


def test_push_and_pull_print_the_link_to_the_folder(project, capsys, tmp_path):  # noqa: F811
    assert run(project, "push") == 0
    published = (tmp_path / "published" / "official").resolve().as_uri()
    assert f"Link:      {published}" in capsys.readouterr().out
    assert run(project, "pull", "--to", str(tmp_path / "pulled")) == 0
    assert f"Link:      {published}" in capsys.readouterr().out
