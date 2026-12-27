"""`InputFiles` that also remembers which files were read, so a guide can say where each one came from."""
from pathlib import Path

from . import input_sources
from .input_files import InputFiles


class ReadInputs(InputFiles):
    def __init__(self, input_root, output_root=None):
        super().__init__(input_root, output_root)
        self.read: set[str] = set()

    def files(self, *patterns: str) -> list[Path]:
        found = super().files(*patterns)
        self.read.update(path.relative_to(self.input_root).as_posix() for path in found)
        return found

    def sources_markdown(self) -> str:
        """A Markdown list of the files read so far and where each came from (see `input_sources.markdown_list`)."""
        return input_sources.markdown_list(self.input_root, sorted(self.read))
