"""Markdown placed early in a report whose text depends on calculations made later.

Mark the position with a Markdown cell tagged ``deferred-markdown:<name>`` (a summary at
the top, say). A later code cell, once the numbers exist, calls
``deferred_markdown(text, name)`` from ``report_display``. At export the slot cell is
replaced, in place and in notebook order, by that text. The text is stored in the
notebook's outputs, so export needs no live variables.

Missing, duplicate and unmatched values fail. An empty string deliberately omits the
block, for example a commentary section that is switched off.

Adapted from FlockData ``flock/report_export.py`` at 507d2c4
(``preview_deferred_markdown`` and ``resolve_deferred_markdown``).
"""
import nbformat

from .report_display import MIME

SLOT_TAG_PREFIX = "deferred-markdown:"
KIND = "deferred"


def slot_name(cell) -> str | None:
    """The slot a cell marks, or None when it is not a slot."""
    names = [tag[len(SLOT_TAG_PREFIX):] for tag in cell.metadata.get("tags", []) if tag.startswith(SLOT_TAG_PREFIX)]
    if not names:
        return None
    if len(names) != 1 or not names[0] or cell.cell_type != "markdown" or "report_internal" in cell.metadata.get("tags", []):
        raise ValueError("A deferred-markdown slot must be one Markdown cell with one slot tag, "
                         "and cannot be report_internal")
    return str(names[0])


def slots(notebook) -> dict[str, int]:
    """Slot name -> index of its cell, in notebook order. Names must be unique."""
    found: dict[str, int] = {}
    for index, cell in enumerate(notebook.cells):
        name = slot_name(cell)
        if name is None:
            continue
        if name in found:
            raise ValueError(f"Duplicate deferred-markdown slot: {name}")
        found[name] = index
    return found


def values(notebook) -> dict[str, str]:
    """The text each ``deferred_markdown`` call produced. A name may be produced only once."""
    found: dict[str, str] = {}
    for cell in notebook.cells:
        if cell.cell_type != "code":
            continue
        for output in cell.get("outputs", []):
            payload = output.get("data", {}).get(MIME)
            if not payload or payload.get("kind") != KIND:
                continue
            name = payload["name"]
            if name in found:
                raise ValueError(f"Duplicate deferred Markdown value: {name}")
            if not isinstance(payload["text"], str):
                raise ValueError(f"Deferred Markdown text must be a string: {name}")
            found[name] = payload["text"]
    return found


def resolve(notebook: nbformat.NotebookNode, *, partial: bool = False) -> dict[str, str]:
    """The text for every slot, failing when a slot has no value or a value has no slot.

    With ``partial=True`` a slot whose value has not been produced yet is left out of the
    result instead of failing (work in progress); a value with no slot still fails.
    """
    positions, texts = slots(notebook), values(notebook)
    missing = sorted(set(positions) - set(texts))
    if missing and not partial:
        raise ValueError(f"Missing final Markdown for {missing}: run the cell that calls deferred_markdown first")
    unplaced = sorted(set(texts) - set(positions))
    if unplaced:
        raise ValueError(f"Deferred Markdown has no source slot: {unplaced}")
    return texts
