"""What the library's publishing commands need to know about this project."""
from __future__ import annotations

from typing import TYPE_CHECKING

from civic_notebook_tools import gdrive
from civic_notebook_tools.runner.publishing import RunnerPublishingProject

from .config import Registry

if TYPE_CHECKING:  # only for the annotation
    from civic_notebook_tools.runner.runner import Runner

# A project made from the template has its own here, and in scripts/bootstrap.sh and scripts/bootstrap.py.
REPOSITORY = "SuspectClass/ScottDataNotebookTemplate"


class Publishing(RunnerPublishingProject):
    registry_class = Registry
    repository = REPOSITORY
    generator = "notebook_project.storage/1"  # recorded in each publication.json

    def runner(self) -> Runner:
        from .runner import ProjectRunner  # imported here: a notebook imports this module, and needs no runner

        return ProjectRunner(self.code_root, self.config)


PUBLISHING = Publishing()
gdrive.enable(PUBLISHING)  # Google Drive locations; the setup help links to this repository
reproduce_section = PUBLISHING.reproduce_section  # what a notebook writes into its guide
