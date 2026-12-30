"""The `Link:` a command prints for a Google Drive folder (registered in notebook_project/storage)."""
from civic_notebook_tools.storage.links import folder_link
from notebook_project.storage.gdrive import GDriveStorage


def test_drive_gets_a_folder_url():
    assert folder_link(GDriveStorage(None, "abc_-123")) == "https://drive.google.com/drive/folders/abc_-123"
