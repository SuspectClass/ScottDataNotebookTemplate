"""What the library's publishing commands need to know about this project."""
from pathlib import Path

from civic_notebook_tools import gdrive
from civic_notebook_tools.storage.publishing_project import PublishingProject

from .config import Registry

# A project made from the template has its own here, and in scripts/bootstrap.sh and scripts/bootstrap.py.
REPOSITORY = "SuspectClass/ScottDataNotebookTemplate"


class Publishing(PublishingProject):
    registry_class = Registry
    repository = REPOSITORY
    generator = "notebook_project.storage/1"  # recorded in each publication.json

    def run_report(self, report_id: str, *, input_root: Path | None = None, output_root: Path | None = None,
                   parameters: dict | None = None) -> Path:
        from .runner import execute  # imported here: a notebook imports this module, and needs no runner

        return execute(self.code_root, config=self.config, report_id=report_id, input_root=input_root,
                       output_root=output_root, parameters=parameters)

    def clean_report(self, report_id: str) -> list[Path]:
        from .runner import clean_exports

        return clean_exports(self.code_root, config=self.config, report_id=report_id)


PUBLISHING = Publishing()
gdrive.enable(PUBLISHING)  # Google Drive locations; the setup help links to this repository
reproduce_section = PUBLISHING.reproduce_section  # what a notebook writes into its guide
