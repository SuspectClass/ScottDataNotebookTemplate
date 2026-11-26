"""Saved-output contract, version 1; independent of a running kernel."""
import csv
import io
from IPython.display import display
from .config import safe_name

MIME = "application/vnd.notebook-report.v1+json"


def emit(payload: dict, **representations: str) -> None:
    display({MIME: payload, **representations}, raw=True)


def markdown(text: str, name: str) -> None:
    emit({"kind": "markdown", "name": safe_name(name), "text": text}, **{"text/markdown": text})


def table(frame, name: str) -> None:
    """Bound report tables deliberately in the notebook before displaying."""
    def escape(value):
        return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>").replace("\r", "")
    rows = [list(frame.columns)] + frame.fillna("Unavailable").astype(str).values.tolist()
    lines = ["| " + " | ".join(escape(v) for v in row) + " |" for row in rows]
    lines.insert(1, "| " + " | ".join("---" for _ in frame.columns) + " |")
    text = "\n".join(lines)
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerows(rows)
    emit({"kind": "table", "name": safe_name(name), "text": text, "tsv": stream.getvalue()}, **{"text/markdown": text})


class ReportDisplay:
    """Adapted from flock.report_display; counters belong to one report run."""

    def __init__(self):
        self._table_number = 0

    def display_table(self, frame, caption: str, name: str, contract=None) -> None:
        """Display a published table; a ``Table`` contract must match its columns exactly."""
        if contract is not None:
            contract.validate(frame)
        self._table_number += 1
        markdown(f"**Table {self._table_number}. {caption}**", f"caption_{name}")
        table(frame, name)

    def preview_table(self, frame, caption: str, *, columns=None, limit=20,
                      rename=None, export_name=None) -> None:
        # Interactive QA only: deliberately not identified as report output.
        from IPython.display import Markdown
        selected = frame.loc[:, columns] if columns is not None else frame
        if rename:
            selected = selected.rename(columns=rename)
        display(selected.head(limit))
        note = f"{caption}: showing {min(limit, len(frame)):,} of {len(frame):,} rows."
        if export_name:
            note += f" Complete table: {export_name}."
        display(Markdown(note))
