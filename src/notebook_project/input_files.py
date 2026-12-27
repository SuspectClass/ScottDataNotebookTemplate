"""The input files a notebook reads, recorded for the run's manifest.

Read each input through ``InputFiles``: it finds the files under the input root, fails with a clear
message when one is missing, and (in an automated run) records each file's hash in the exports'
``manifest.json`` as a partial manifest, status ``unsealed``, holding only ``inputs``. After the run
the seal reads that, takes nothing else from it, and writes the real manifest over it. Only the
notebook knows which files it read, so it is the one source of that fact; a file it reads without
going through here is not recorded.

In an interactive session pass no ``output_root``: files are found and checked, nothing is written.
"""
from pathlib import Path

from . import input_sources
from .config import expand_inputs
from .run_manifest import UNSEALED, file_digest, read_manifest, write_manifest


class InputFiles:
    def __init__(self, input_root, output_root=None):
        self.input_root = Path(input_root)
        self.output_root = None if output_root is None else Path(output_root)
        self.read: set[str] = set()  # the names found so far, under the input root

    def files(self, *patterns: str) -> list[Path]:
        """The files matching exact names or glob patterns under the input root, sorted.

        Every pattern must match at least one file. The files are hashed as they are found, just
        before you read them.
        """
        found = expand_inputs(self.input_root, list(patterns))
        self.read.update(path.relative_to(self.input_root).as_posix() for path in found)
        if self.output_root is not None:
            self._record(self.output_root, found)
        return found

    def file(self, name: str) -> Path:
        """The one file ``name`` (it must match exactly one)."""
        found = self.files(name)
        if len(found) != 1:
            raise ValueError(f"{name!r} matches {len(found)} files; use files() for a pattern")
        return found[0]

    def sources_markdown(self, table: str) -> str:
        """A Markdown list of the files read so far and where each came from, from the report's `input_sources`
        table (see `input_sources.markdown_list`), for the guide."""
        return input_sources.markdown_list(self.input_root, sorted(self.read), table)

    def _record(self, output_root: Path, found: list[Path]) -> None:
        manifest = read_manifest(output_root) if output_root.is_dir() else None
        if manifest is None:
            manifest = {"status": UNSEALED, "inputs": {}}
        elif manifest.get("status") != UNSEALED:
            raise ValueError(f"{output_root} already holds a sealed manifest; a run writes into an empty folder")
        for path in found:
            manifest["inputs"][path.relative_to(self.input_root).as_posix()] = file_digest(path)
        output_root.mkdir(parents=True, exist_ok=True)
        write_manifest(output_root, manifest)
