"""The command groups this project takes from the library: `snapshot`, `publications` and `data`, each the
poe task of the same name; `execute` and `clean-exports`; `compare-exports`, `reproduce`, `checkout-run`,
`build-and-publish` and `reproduce-published`; `gdrive-login` with `gdrive-token`; `materialize`, `sync`, `notebook`
and `vscode`; and `hygiene`, `versions` and `worktree-remove`.

Change a command by overriding it in the group's subclass here.
"""
import sys

from civic_notebook_tools.commands.command_line import CommandLine
from civic_notebook_tools.devtools.commands import DevToolCommands
from civic_notebook_tools.gdrive.commands import GoogleDriveCommands
from civic_notebook_tools.notebooks.commands import NotebookCommands
from civic_notebook_tools.reproduction.commands import ReproductionCommands
from civic_notebook_tools.runner.commands import RunCommands
from civic_notebook_tools.snapshot.cli import SnapshotCommands
from civic_notebook_tools.storage.cli import PublicationCommands
from civic_notebook_tools.storage.data_cli import DataCommands

from .config import Registry
from .publishing import PUBLISHING
from .runner import ProjectRunner
from .snapshot_adapter import SnapshotAdapter


class ProjectSnapshot(SnapshotCommands):
    adapter_class = SnapshotAdapter


class ProjectRun(RunCommands):
    runner_class = ProjectRunner


class ProjectNotebooks(NotebookCommands):
    registry_class = Registry


class ProjectReproduction(ReproductionCommands):
    adapter_class = SnapshotAdapter


PUBLICATIONS = PublicationCommands(PUBLISHING)
DATA = DataCommands(PUBLISHING)
REPRODUCTION = ProjectReproduction(PUBLISHING, publications=PUBLICATIONS, data=DATA)
COMMANDS = CommandLine([ProjectSnapshot(), ProjectRun(), PUBLICATIONS, DATA, GoogleDriveCommands(PUBLISHING), REPRODUCTION,
                        ProjectNotebooks(), DevToolCommands()])


def snapshot(argv: list[str] | None = None) -> int:
    return COMMANDS.run_group("snapshot", argv)


def main(argv: list[str] | None = None) -> int:
    """`GROUP ...` runs one group as a program named after it, so its usage line starts with that name."""
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in COMMANDS.commands:
        return COMMANDS.run_group(args[0], args[1:])
    return COMMANDS.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
