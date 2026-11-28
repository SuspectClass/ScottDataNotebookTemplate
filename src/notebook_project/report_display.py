"""Saved-output contract, version 1; independent of a running kernel."""
import csv
import io
import re
from IPython.display import display
from .config import safe_name

MIME = "application/vnd.notebook-report.v1+json"


def emit(payload: dict, **representations: str) -> None:
    display({MIME: payload, **representations}, raw=True)


def markdown(text: str, name: str) -> None:
    emit({"kind": "markdown", "name": safe_name(name), "text": text}, **{"text/markdown": text})


def deferred_markdown(text: str, name: str) -> None:
    """Fill the ``deferred-markdown:<name>`` slot cell with ``text`` at export.

    Call it once, after the calculations the text depends on. The text also previews in
    the notebook. An empty string omits the slot's block from the report.
    """
    representations = {"text/markdown": text} if text else {}
    emit({"kind": "deferred", "name": safe_name(name), "text": text}, **representations)


def _is_styler(value) -> bool:
    return hasattr(value, "to_string") and hasattr(value, "data") and hasattr(value, "caption")


_SEP = "\x1f"  # ASCII unit separator: delimits cells of Styler.to_string output


def _styler_markdown(styler, name: str) -> str:
    """Render a Styler's formatted text (not its CSS) as a Markdown pipe table.

    Uses the public ``Styler.to_string``, which applies number formats, ``na_rep``
    and hidden rows/columns. Row and column labels are not merged: every row repeats
    its index labels, and multi-level column headers are joined with " / ". A
    newline in any cell is rejected, because ``to_string`` cannot distinguish it from
    the end of a row.
    """
    lines = styler.to_string(delimiter=_SEP, sparse_index=False, sparse_columns=False).split("\n")[:-1]
    if not lines:
        raise ValueError(f"Styler for {name!r} has no rows to publish")
    data = styler.data
    # Hiding the last column leaves a stray trailing delimiter on every line.
    expected = (len(data.columns) - len(styler.hidden_columns)
                + sum(not hidden for hidden in styler.hide_index_))
    if lines[0].count(_SEP) + 1 == expected + 1 and all(line.endswith(_SEP) for line in lines):
        lines = [line[:-1] for line in lines]
    width = lines[0].count(_SEP) + 1
    raw = [*map(str, data.to_numpy().ravel()), *map(str, data.index), *map(str, data.columns)]
    if any(line.count(_SEP) != width - 1 for line in lines) or any("\n" in v or "\r" in v for v in raw):
        raise ValueError(f"Styler for {name!r}: cell text must not contain newlines or U+001F")
    rows = [line.split(_SEP) for line in lines]
    body_count = len(data) - len(styler.hidden_rows)
    head, body = rows[:len(rows) - body_count], rows[len(rows) - body_count:]
    # hide(axis="columns") leaves no header, but a Markdown table needs one.
    header = [""] * width if not head else [
        " / ".join(dict.fromkeys(part for part in column if part)) for column in zip(*head)]

    def cell(value: str) -> str:
        return value.replace("\\", "\\\\").replace("|", "\\|").strip()

    out = ["| " + " | ".join(map(cell, header)) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    out += ["| " + " | ".join(map(cell, row)) + " |" for row in body]
    if styler.caption:
        out.append(": " + re.sub(r"\s+", " ", styler.caption).strip())
    return "\n".join(out)


def table(frame, name: str) -> None:
    """Bound report tables deliberately in the notebook before displaying.

    ``frame`` is a DataFrame or a pandas Styler. A Styler contributes its caption
    and its formatted cell text (number formats, ``na_rep``, hidden index/columns);
    CSS styling is not carried into Markdown or DOCX. The TSV artifact always holds
    the unformatted underlying data.
    """
    styler = frame if _is_styler(frame) else None
    if styler is not None:
        frame = styler.data
    def escape(value):
        return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", "<br>").replace("\r", "")
    rows = [list(frame.columns)] + frame.fillna("Unavailable").astype(str).values.tolist()
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerows(rows)
    if styler is not None:
        text = _styler_markdown(styler, name)
    else:
        lines = ["| " + " | ".join(escape(v) for v in row) + " |" for row in rows]
        lines.insert(1, "| " + " | ".join("---" for _ in frame.columns) + " |")
        text = "\n".join(lines)
    emit({"kind": "table", "name": safe_name(name), "text": text, "tsv": stream.getvalue()}, **{"text/markdown": text})


class ReportDisplay:
    """Adapted from flock.report_display; counters belong to one report run."""

    def __init__(self):
        self._table_number = 0
        self._table_numbers: dict[str, int] = {}  # a table keeps its number when its cell is rerun

    def display_table(self, frame, caption: str, name: str, contract=None) -> None:
        """Display a published table; a ``Table`` contract must match its columns exactly.

        ``frame`` may be a Styler without a caption of its own; the numbered
        caption comes from ``caption``.
        """
        data = frame.data if _is_styler(frame) else frame
        if _is_styler(frame) and frame.caption:
            raise ValueError(f"Table {name!r}: pass the caption to display_table, not the Styler")
        if contract is not None:
            contract.validate(data)
        if name not in self._table_numbers:
            self._table_number += 1
            self._table_numbers[name] = self._table_number
        markdown(f"**Table {self._table_numbers[name]}. {caption}**", f"caption_{name}")
        table(frame, name)

    def preview_table(self, frame, caption: str, *, columns=None, limit=20,
                      rename=None, export_name=None, name=None) -> None:
        """Show a bounded preview of ``frame``.

        Without ``name`` the preview is notebook-only and never exported. With
        ``name`` the displayed subset is published as a numbered table, followed by
        a note, when rows were cut, saying how many rows are shown and (given
        ``export_name``) which artifact holds the complete table.
        """
        selected = frame.loc[:, columns] if columns is not None else frame
        if rename:
            selected = selected.rename(columns=rename)
        shown = selected.head(limit)
        if name is None:
            from IPython.display import Markdown
            display(shown)
            note = f"{caption}: showing {min(limit, len(frame)):,} of {len(frame):,} rows."
            if export_name:
                note += f" Complete table: {export_name}."
            display(Markdown(note))
            return
        safe_name(name)
        self.display_table(shown, caption, name)
        if len(frame) > limit:
            note = f"Showing {limit:,} of {len(frame):,} rows."
            if export_name:
                note = f"Showing {limit:,} of {len(frame):,} rows; the complete table is exported as `{export_name}`."
            markdown(note, f"{name}-note")
