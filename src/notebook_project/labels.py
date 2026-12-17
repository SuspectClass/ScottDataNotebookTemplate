"""The closing lines every command prints: `Label: value`, aligned, folders as absolute paths.

The same nouns mean the same thing everywhere. A *run* is the folder one execution makes; its *exports* are the
sealed folder inside it (the one with manifest.json), which is what publishing, comparing, reproducing and
verifying take; *data* is the input folder; a *location* is a named place a run or its data is published to.
What is printed under `Exports:` is exactly the folder to hand to the next command.
"""
from pathlib import Path


def lines(*rows: tuple[str, str | Path | None]) -> str:
    """`rows` as aligned `Label: value` lines; a Path is shown absolute and resolved, a None row is skipped."""
    shown = [(label + ":", str(value.expanduser().resolve()) if isinstance(value, Path) else value)
             for label, value in rows if value is not None]
    width = max(len(label) for label, _ in shown)
    return "\n".join(f"{label.ljust(width)}  {value}" for label, value in shown)


def show(*rows: tuple[str, str | Path | None]) -> None:
    print(lines(*rows), flush=True)
