"""A link a person can click to open the folder a command published to or read from.

Written for this project (not copied from the template). A place gets a link by registering a function for its storage
class with `@folder_link.register`; a place with none, or whose folder has no address, gives `None` and the command
prints no `Link:` line. To add a publishing place, register its storage class here (or next to the class).
"""
from functools import singledispatch

from .base import Storage
from .gdrive import GDriveStorage
from .local import LocalStorage


@singledispatch
def folder_link(storage: Storage) -> str | None:
    """A URL that opens the storage's folder, or None when this kind of place has none."""
    return None


@folder_link.register
def _(storage: LocalStorage) -> str | None:
    return storage.root.resolve().as_uri()  # file:///... opens in Finder or a browser on this computer


@folder_link.register
def _(storage: GDriveStorage) -> str | None:
    return f"https://drive.google.com/drive/folders/{storage.folder_id}"
