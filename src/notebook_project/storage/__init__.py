"""Google Drive for the library's storage module (`civic_notebook_tools.storage`).

Importing this registers it: `gdrive:` and drive.google.com folder locations open with `gdrive`, and
commands print a link to them. The Google libraries are imported only when a location is used.
"""
from civic_notebook_tools.storage.links import folder_link
from civic_notebook_tools.storage.locations import register_backend

from . import gdrive

register_backend(gdrive, "gdrive", "https")


@folder_link.register
def _(storage: gdrive.GDriveStorage) -> str | None:
    return f"https://drive.google.com/drive/folders/{storage.folder_id}"
