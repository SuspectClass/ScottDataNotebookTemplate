"""This project's runner: the library's (`civic_notebook_tools.runner`), running this project's reports.

Change how `execute`, `reproduce` and `build-and-publish` run a report here, by overriding `ProjectRunner`'s methods.
"""
from pathlib import Path

import jupytext
import nbformat

from civic_notebook_tools.runner.runner import Runner

from .snapshot_adapter import SnapshotAdapter

# The kernel is not stored in the tracked .py (see jupytext.toml), so a fresh notebook names it
# here and JupyterLab opens it without asking which kernel to use.
KERNELSPEC = {"name": "python3", "display_name": "Python 3 (project environment)", "language": "python"}


class ProjectRunner(Runner):
    adapter_class = SnapshotAdapter


def materialize(source: Path, destination: Path) -> None:
    if destination.exists():
        raise FileExistsError(f"Refusing to replace notebook: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    notebook = jupytext.read(source)
    notebook.metadata.setdefault("kernelspec", dict(KERNELSPEC))
    nbformat.validate(notebook)
    nbformat.write(notebook, destination)
