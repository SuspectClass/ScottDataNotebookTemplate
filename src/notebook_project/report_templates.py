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
        sections.append((order, tags[0].split(":", 1)[1], render(cell.source, values, f"Guide {tags[0]}")))
    if not sections:
        raise ValueError(f"No guide sections tagged {tag_prefix!r}")
    return [(name, text) for _, name, text in sorted(sections)]
