"""Strict tagged Markdown templates; values are formatted, never evaluated."""
from pathlib import Path
from string import Formatter
from typing import Mapping
import nbformat


def templates_from_notebook(notebook) -> dict[str, str]:
    templates: dict[str, str] = {}
    for cell in notebook.cells:
        for tag in cell.metadata.get("tags", []):
            if tag.startswith("markdown-template:"):
                name = tag.split(":", 1)[1]
                if not name or name in templates or cell.cell_type != "markdown":
                    raise ValueError(f"Expected unique Markdown template: {name!r}")
                templates[name] = cell.source
    return templates


def render_markdown_template(name: str, values: Mapping[str, object], *, notebook_path: str | Path) -> str:
    templates = templates_from_notebook(nbformat.read(notebook_path, as_version=4))
    if name not in templates:
        raise ValueError(f"Missing Markdown template: {name}")
    template = templates[name]
    for _, field, _, _ in Formatter().parse(template):
        if field is not None and (not field.isidentifier() or field not in values):
            raise ValueError(f"Template {name}: missing or unsupported placeholder {field!r}")
    return template.format_map(values)


def render_tagged_markdown_cells(tag_prefix: str, values: Mapping[str, object], *,
                                 notebook_path: str | Path) -> list[tuple[str, str]]:
    """Render ordered <prefix>:<number>-<name> sections beside their analysis.

    Returns (section identifier, rendered Markdown); rejects ambiguous ordering.
    Uses the same restricted placeholder contract as ordinary report templates.
    """
    import re
    sections = []
    orders = set()
    for cell in nbformat.read(notebook_path, as_version=4).cells:
        tags = [t for t in cell.metadata.get("tags", []) if t.startswith(f"{tag_prefix}:")]
        if not tags:
            continue
        match = re.fullmatch(r"([0-9]+)-([a-z][a-z0-9_-]*)", tags[0].split(":", 1)[1])
        if len(tags) != 1 or cell.cell_type != "markdown" or not match:
            raise ValueError("Expected one ordered guide tag on a Markdown cell")
        order = int(match[1])
        if order in orders:
            raise ValueError("Duplicate guide section order")
        orders.add(order)
        for _, field, _, _ in Formatter().parse(cell.source):
            if field is not None and (not field.isidentifier() or field not in values):
                raise ValueError(f"Guide {tags[0]}: missing or unsupported placeholder {field!r}")
        sections.append((order, tags[0].split(":", 1)[1], cell.source.format_map(values)))
    if not sections:
        raise ValueError(f"No guide sections tagged {tag_prefix!r}")
    return [(name, text) for _, name, text in sorted(sections)]
