"""What the library's publishing commands need to know about this project."""
from civic_notebook_tools import gdrive
from civic_notebook_tools.storage.publishing_project import PublishingProject

from .config import Registry

# A project made from the template has its own here, and in scripts/bootstrap.sh and scripts/bootstrap.py.
REPOSITORY = "SuspectClass/ScottDataNotebookTemplate"


class Publishing(PublishingProject):
    registry_class = Registry
    repository = REPOSITORY
    generator = "notebook_project.storage/1"  # recorded in each publication.json


PUBLISHING = Publishing()
gdrive.enable(PUBLISHING)  # Google Drive locations; the setup help links to this repository
reproduce_section = PUBLISHING.reproduce_section  # what a notebook writes into its guide
