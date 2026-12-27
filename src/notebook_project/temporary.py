"""Scratch folders follow `TMPDIR` through Python's `tempfile`; refuse a `TMPDIR` it would not use.

`tempfile` passes over a `TMPDIR` that is missing or cannot be written (an unmounted drive, say) and uses the
system folder without a word, which can fill the disk `TMPDIR` was set to spare.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path


def unusable_tmpdir() -> str | None:
    """What to say when `TMPDIR` is set but `tempfile` would not use it, else None."""
    wanted = os.environ.get("TMPDIR")
    if wanted and Path(tempfile.gettempdir()).resolve() != Path(wanted).resolve():
        return f"TMPDIR={wanted} cannot be used (is it mounted and writable?); fix or unset it"
    return None
