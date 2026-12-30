"""The command groups this project takes from the library: `snapshot`, `publications` and `data`, each the
poe task of the same name, and `gdrive-login` with `gdrive-token`.

Change a command by overriding it in the group's subclass here.
"""
import sys

from civic_notebook_tools.commands.command_line import CommandLine
from civic_notebook_tools.gdrive.commands import GoogleDriveCommands
from civic_notebook_tools.snapshot.cli import SnapshotCommands
from civic_notebook_tools.storage.cli import PublicationCommands
from civic_notebook_tools.storage.data_cli import DataCommands

from .publishing import PUBLISHING
from .snapshot_adapter import SnapshotAdapter


class ProjectSnapshot(SnapshotCommands):
    adapter_class = SnapshotAdapter


PUBLICATIONS = PublicationCommands(PUBLISHING)
DATA = DataCommands(PUBLISHING)
COMMANDS = CommandLine([ProjectSnapshot(), PUBLICATIONS, DATA, GoogleDriveCommands(PUBLISHING)])


def snapshot(argv: list[str] | None = None) -> int:
    return COMMANDS.run_group("snapshot", argv)


def main(argv: list[str] | None = None) -> int:
    """`GROUP ...` runs one group as a program named after it, so its usage line starts with that name."""
    args = sys.argv[1:] if argv is None else argv
    if args and args[0] in COMMANDS.groups:
        return COMMANDS.run_group(args[0], args[1:])
    return COMMANDS.main(args)


if __name__ == "__main__":
    raise SystemExit(main())
