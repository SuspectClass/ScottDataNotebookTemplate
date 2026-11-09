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
