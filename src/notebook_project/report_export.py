"""Export a saved notebook using only explicitly identified report outputs."""
import base64
from copy import deepcopy
from pathlib import Path
import shutil
import subprocess
import nbformat
from nbconvert import MarkdownExporter
from .config import Report, relative_path, safe_name
from .report_display import MIME
from .report_templates import templates_from_notebook


def export_report(executed: Path, destination: Path, report: Report) -> None:
    notebook = nbformat.read(executed, as_version=4)
    nbformat.validate(notebook)
    if any(output.output_type == "error" for cell in notebook.cells if cell.cell_type == "code" for output in cell.outputs):
        raise ValueError("Cannot export a notebook containing execution errors")
    if any(cell.execution_count is None for cell in notebook.cells if cell.cell_type == "code" and cell.source.strip()):
        raise ValueError("Cannot export an unexecuted notebook")
    templates = templates_from_notebook(notebook)
    if not set(report.required_templates).issubset(templates):
        raise ValueError("Required template sources are missing")
    pandoc = shutil.which("pandoc")
    if not pandoc:
        raise RuntimeError("Pandoc is required for DOCX export; install it and retry")
    if destination.exists() and any(destination.iterdir()):
        raise FileExistsError(f"Export destination must be empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    filtered = deepcopy(notebook)
    filtered.cells = []
    seen: set[tuple[str, str]] = set()
    for cell in notebook.cells:
        tags = cell.metadata.get("tags", [])
        if (set(tags) & {"report_internal", "parameters", "injected-parameters"}
                or any(t.startswith("markdown-template:") for t in tags)):
            continue
        if cell.cell_type == "markdown":
            filtered.cells.append(deepcopy(cell))
        elif cell.cell_type == "code":
            for output in cell.outputs:
                payload = output.get("data", {}).get(MIME)
                if not payload:
                    continue
                kind, name = payload["kind"], safe_name(payload["name"])
                if (kind, name) in seen:
                    raise ValueError(f"Duplicate report output: {kind}/{name}")
                seen.add((kind, name))
                if kind == "figure":
                    if name not in report.figures or payload["alt"] != report.figures[name]:
                        raise ValueError(f"Unknown figure or inconsistent alt text: {name}")
                    image = destination / "media" / f"{name}.png"
                    image.parent.mkdir(exist_ok=True)
                    image.write_bytes(base64.b64decode(payload["png"], validate=True))
                    alt = payload["alt"].replace("[", "\\[").replace("]", "\\]").replace("\n", " ")
                    text = f"![{alt}](media/{name}.png)"
                elif kind in {"markdown", "table"}:
                    text = payload["text"]
                    if kind == "table":
                        table_path = destination / "tables" / f"{name}.tsv"
                        table_path.parent.mkdir(exist_ok=True)
                        table_path.write_text(payload["tsv"], encoding="utf-8")
                else:
                    raise ValueError(f"Unknown report output kind: {kind}")
                filtered.cells.append(nbformat.v4.new_markdown_cell(text))
    expected = ({("markdown", name) for name in report.required_templates}
                | {("figure", name) for name in report.figures}
                | {("table", name) for name in report.required_tables})
    if not expected.issubset(seen):
        raise ValueError(f"Missing required rendered content: {sorted(expected - seen)}")
    markdown, _ = MarkdownExporter().from_notebook_node(filtered)
    markdown_path = destination / f"{report.slug}.md"
    markdown_path.write_text(markdown, encoding="utf-8")
    subprocess.run([pandoc, str(markdown_path), "--from=markdown", "--to=docx",
                    f"--resource-path={destination}",
                    "--output", str(destination / f"{report.slug}.docx")], check=True, cwd=destination)
    for artifact in report.required_artifacts:
        path = destination / relative_path(artifact)
        if not path.is_file() or not path.stat().st_size:
            raise ValueError(f"Missing or empty required artifact: {artifact}")
