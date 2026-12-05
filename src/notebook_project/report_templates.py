"""Tagged Markdown templates; values are formatted, never evaluated.

A placeholder is a name from the supplied values, optionally followed by attribute and
index lookups, and a format specification: ``{count:,}``, ``{person.name}``,
``{states[0]}``, ``{stats[mean]:.1f}`` (Python's ``str.format`` field syntax; an index
key is written without quotes). Every root name must be in the supplied values, and
attributes starting with an underscore are rejected. Nothing is called or evaluated.
"""
from pathlib import Path
import re
from string import Formatter
from typing import Mapping
import nbformat

_ROOT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_LOOKUPS = re.compile(r"(\.[A-Za-z][A-Za-z0-9_]*|\[[^\]]*\])*")  # .attribute (no leading underscore) or [index]


def _check_placeholders(template: str, values: Mapping[str, object], label: str) -> None:
    try:
        fields = list(Formatter().parse(template))
    except ValueError as error:  # unbalanced braces and similar
        raise ValueError(f"{label}: malformed placeholder ({error})") from error
    for _, field, spec, _ in fields:
        if field is None:
            continue
        root = _ROOT.match(field)
        if root is None or root.group() not in values or not _LOOKUPS.fullmatch(field[root.end():]):
            raise ValueError(f"{label}: missing or unsupported placeholder {field!r}")
        if spec:  # replacement fields can nest inside a format specification
            _check_placeholders(spec, values, label)


def render(template: str, values: Mapping[str, object], label: str) -> str:
    """Format ``template`` with ``values``, checking every placeholder first."""
    _check_placeholders(template, values, label)
    try:
        return Formatter().vformat(template, (), values)
    except (KeyError, AttributeError, IndexError, TypeError, ValueError) as error:
        raise ValueError(f"{label}: could not render ({type(error).__name__}: {error})") from error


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
    return render(templates[name], values, f"Template {name}")


_SECTION_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")


def _named_tags(cell, prefix: str) -> list[str]:
    return [tag.split(":", 1)[1] for tag in cell.metadata.get("tags", []) if tag.startswith(f"{prefix}:")]


def render_tagged_markdown_cells(tag_prefix: str, values: Mapping[str, object], *,
                                 notebook_path: str | Path,
                                 slot_prefix: str = "guide-slot") -> list[tuple[str, str]]:
    """Render the Markdown cells tagged ``<tag_prefix>:<name>`` as guide sections.

    Returns (section name, rendered Markdown) in notebook order, so a section sits beside
    the analysis it documents. A Markdown cell tagged ``<slot_prefix>:<name>`` places the
    section of that name there instead of where its own cell is (the way a
    ``deferred-markdown`` slot places report text). Names are unique; a slot with no section
    fails. Uses the same restricted placeholder contract as ordinary report templates.
    """
    cells = nbformat.read(notebook_path, as_version=4).cells
    sections: dict[str, str] = {}
    slots: set[str] = set()
    layout: list[tuple[str, str]] = []  # ("section" | "slot", name), in notebook order
    for cell in cells:
        for kind, prefix in (("section", tag_prefix), ("slot", slot_prefix)):
            tags = _named_tags(cell, prefix)
            if not tags:
                continue
            if len(tags) != 1 or cell.cell_type != "markdown" or not _SECTION_NAME.fullmatch(tags[0]):
                raise ValueError(f"Expected one {prefix}:<name> tag on a Markdown cell, with a name like 'inputs'")
            name = tags[0]
            if kind == "section":
                if name in sections:
                    raise ValueError(f"Duplicate guide section: {name}")
                sections[name] = render(cell.source, values, f"Guide {tag_prefix}:{name}")
            else:
                if name in slots:
                    raise ValueError(f"Duplicate guide slot: {name}")
                slots.add(name)
            layout.append((kind, name))
    if not sections:
        raise ValueError(f"No guide sections tagged {tag_prefix!r}")
    if unmatched := sorted(slots - set(sections)):
        raise ValueError(f"Guide slots with no section: {unmatched}")
    return [(name, sections[name]) for kind, name in layout if (kind == "slot") == (name in slots)]
