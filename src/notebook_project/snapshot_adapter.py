"""This project's snapshot adapter: the library's, reading this project's report registry.

Change how snapshots treat this project's reports here, by overriding `SnapshotAdapter`'s methods.
"""
from civic_notebook_tools.snapshot.adapter import RegistrySnapshotAdapter

from .config import Registry


class SnapshotAdapter(RegistrySnapshotAdapter):
    registry_class = Registry
