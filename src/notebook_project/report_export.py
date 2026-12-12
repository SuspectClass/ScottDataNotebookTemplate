"""Export a saved notebook using only explicitly identified report outputs."""
import base64
from copy import deepcopy
from pathlib import Path
import nbformat
from nbconvert import MarkdownExporter
from . import deferred_markdown
from .config import Report, relative_path, safe_name
from .data_methods_export import finish_docx, find_pandoc, markdown_to_docx, write_data_and_methods_guide
from .report_display import MIME
from .report_templates import templates_from_notebook
from .run_manifest import MANIFEST_FILE, UNSEALED, read_manifest


def export_report(executed: Path, destination: Path, report: Report) -> None:
    """Export a fully executed notebook file; refuses errors and unexecuted cells."""
    notebook = nbformat.read(executed, as_version=4)
    nbformat.validate(notebook)
    validate_execution(notebook)
    export_notebook(notebook, destination, report)


def _is_partial_manifest(path: Path) -> bool:
    """The partial manifest a notebook leaves in the exports as it reads its inputs."""
    return path.name == MANIFEST_FILE and (read_manifest(path.parent) or {}).get("status") == UNSEALED


def validate_execution(notebook: nbformat.NotebookNode) -> None:
    """Refuse a notebook that failed, was never fully run, or whose Papermill run did not finish.

    Adapted from FlockData ``validate_saved_execution`` (flock/report_export.py at 507d2c4).
    """
    if any(output.output_type == "error" for cell in notebook.cells if cell.cell_type == "code" for output in cell.outputs):
        raise ValueError("Cannot export a notebook containing execution errors")
    if any(cell.execution_count is None for cell in notebook.cells if cell.cell_type == "code" and cell.source.strip()):
        raise ValueError("Cannot export an unexecuted notebook")
    papermill = notebook.metadata.get("papermill", {})
    # Papermill records the exception flag and the run's start and end; a run that was
    # interrupted or failed leaves an exception or a start without an end.
    if papermill.get("exception") or ("end_time" in papermill and not papermill["end_time"]) or (
            papermill.get("start_time") and not papermill.get("end_time")):
        raise ValueError("Cannot export a notebook whose Papermill run did not finish successfully")


def export_notebook(notebook: nbformat.NotebookNode, destination: Path, report: Report, *,
                    partial: bool = False) -> list[str]:
    """Write the report files for ``notebook`` (cells with their outputs) into an empty directory.

    Everything the report declares must be present, or the export fails. With
    ``partial=True`` the missing required pieces are returned (and skipped) instead, so
    work in progress can be previewed; an empty list means the export was complete.
    """
    templates = templates_from_notebook(notebook)
    if not set(report.required_templates).issubset(set(templates) | set(deferred_markdown.slots(notebook))):
        raise ValueError("Required template sources are missing")
    pandoc = find_pandoc("for DOCX export; install it and retry")
    if destination.exists() and any(p for p in destination.iterdir() if not _is_partial_manifest(p)):
        raise FileExistsError(f"Export destination must be empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    filtered = deepcopy(notebook)
    filtered.cells = []
    guide: dict[str, str] = {}
    descriptions: dict[str, str] = {}  # figure file name -> the alt text its cell gave
    seen: set[tuple[str, str]] = set()
    missing: list[str] = []
    deferred = deferred_markdown.resolve(notebook, partial=partial)  # slot name -> text, validated
    for cell in notebook.cells:
        tags = cell.metadata.get("tags", [])
        slot = deferred_markdown.slot_name(cell)
        if slot is not None:  # replaced, in place, by text produced later in the run
            if slot not in deferred:  # partial export, and the cell that fills it has not run
                missing.append(f"deferred text for {slot!r}")
                continue
            seen.add(("markdown", slot))
            if deferred[slot]:
                filtered.cells.append(nbformat.v4.new_markdown_cell(deferred[slot]))
            continue
        if (set(tags) & {"report_internal", "parameters", "injected-parameters"}
                or any(t.startswith(("markdown-template:", "data-guide:", "guide-slot:")) for t in tags)):
            continue
        if cell.cell_type == "markdown":
            filtered.cells.append(deepcopy(cell))
        elif cell.cell_type == "code":
            for output in cell.outputs:
                payload = output.get("data", {}).get(MIME)
                if not payload or payload["kind"] == deferred_markdown.KIND:  # used by its slot above
                    continue
                if payload["kind"] == "guide":
                    name = payload["name"]
                    if name not in report.guide_sections or name in guide:
                        raise ValueError(f"Unknown or duplicate guide section: {name}")
                    if not isinstance(payload["text"], str) or not payload["text"].strip():
                        raise ValueError(f"Empty guide section: {name}")
                    guide[name] = payload["text"]
                    continue
                kind, name = payload["kind"], safe_name(payload["name"])
                if (kind, name) in seen:
                    raise ValueError(f"Duplicate report output: {kind}/{name}")
                seen.add((kind, name))
                if kind == "figure":
                    if name not in report.figure_names:
                        raise ValueError(f"Unknown figure (not a media/{name}.png in required_artifacts): {name}")
                    if not isinstance(payload.get("alt"), str) or not payload["alt"].strip():
                        raise ValueError(f"Figure without alt text: {name}")
                    descriptions[f"{name}.png"] = payload["alt"]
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
                | {("figure", name) for name in report.figure_names}
                | {("table", name) for name in report.required_tables})
    unfinished = {name for _, name in expected - seen}  # what a partial report still lacks, for its banner
    if not expected.issubset(seen):
        if not partial:
            raise ValueError(f"Missing required rendered content: {sorted(expected - seen)}")
        missing.append(f"rendered content {sorted(expected - seen)}")
    guide_complete = set(guide) == set(report.guide_sections)
    if not guide_complete:
        if not partial:
            raise ValueError(f"Missing required guide sections: {sorted(set(report.guide_sections) - set(guide))}")
        missing.append(f"guide sections {sorted(set(report.guide_sections) - set(guide))}")
        unfinished.add("the Data and Methods Guide")
    markdown, _ = MarkdownExporter().from_notebook_node(filtered)
    if missing:  # so a partial report cannot pass for a finished one when its files are shared
        markdown = ("> **Partial preview, not a finished report.** Not yet produced: "
                    + (", ".join(sorted(unfinished)) or "required files") + ".\n\n" + markdown)
    markdown_path = destination / f"{report.slug}.md"
    markdown_path.write_text(markdown, encoding="utf-8")
    markdown_to_docx(pandoc, markdown, markdown_path.with_suffix(".docx"), resource_path=destination)
    finish_docx(markdown_path.with_suffix(".docx"),
                figure_descriptions=descriptions)
    if report.guide_sections and guide_complete:
        text = "\n\n".join(guide.values()) + "\n"  # in the order the notebook rendered them
        title, _, _ = text.partition("\n")
        if not title.startswith("# "):
            raise ValueError("The first guide section must begin with a '# ' document title")
        write_data_and_methods_guide(text, destination, title=title[2:], stem=f"{report.slug}-data-and-methods")
    absent_files = []
    for artifact in report.required_artifacts:
        path = destination / relative_path(artifact)
        if not path.is_file() or not path.stat().st_size:
            if not partial:
                raise ValueError(f"Missing or empty required artifact: {artifact}")
            absent_files.append(artifact)
    if absent_files:
        missing.append(f"required files not written: {', '.join(absent_files)}")
    return missing
