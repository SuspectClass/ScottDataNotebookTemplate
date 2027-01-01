"""This project's runner: the library's (`civic_notebook_tools.runner`), running this project's reports.

Change how `execute`, `reproduce` and `build-and-publish` run a report here, by overriding `ProjectRunner`'s methods.
"""
from civic_notebook_tools.runner.runner import Runner

from .snapshot_adapter import SnapshotAdapter

class ProjectRunner(Runner):
    adapter_class = SnapshotAdapter
