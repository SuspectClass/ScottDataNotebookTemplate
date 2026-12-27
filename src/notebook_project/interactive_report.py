"""Build the report from what you have run in an interactive notebook session.

Create one ``InteractiveReport`` in a setup cell, run the notebook as usual, and call
``session.export(report, project_root=...)`` in the last cell. (A run by ``poe execute`` ends
with ``session.write(report, OUTPUT_ROOT)`` instead, which writes only the files; the runner
seals and publishes them.) The session records what
each cell displays as it runs (independent of autosave), and the export writes the same
files ``poe execute`` would, to ``<output_root>/<report id>/``, then previews the report
Markdown in the notebook. It uses the same exporter, so a report that exports here
exports there.

Because a session is not a fresh run from the top, the manifest it writes is always
``mixed`` with the reason. Use ``poe execute`` for a complete run.

What the export can and cannot see: it reads the notebook's structure (cell order, tags,
Markdown cells) from the file on disk, and what each code cell displayed from the kernel.
Edits in the browser that have not been saved are invisible to the kernel, so every export
reports when the notebook file was last saved and warns when that is earlier than your
last cell run.

The export refuses to run when a cell failed, a cell has not run in this session, or a
cell's source in the saved notebook differs from what ran. Only saved edits can be seen:
text typed in the browser and not yet saved is invisible to the kernel, so save first. ``allow_partial=True`` previews work
in progress instead: unrun cells are left out and what the report still lacks is listed.

Adapted from FlockData ``flock/report_export.py`` at 507d2c4 (``InteractiveReport``).
"""
import base64
from copy import deepcopy
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import linecache
import os
import re
import sys
import tempfile
import time
import uuid

import nbformat

from .config import TemplateReport, output_directory
from civic_notebook_tools.provenance.git_provenance import git_state, warn_if_unclean
from .report_export import export_notebook
from civic_notebook_tools.provenance.run_manifest import INTERACTIVE, MIXED, SCHEMA_VERSION, mark_mixed, publish_files, read_manifest, unlisted_files, write_manifest

_SESSION_ATTRIBUTE = "_notebook_project_report_capture"


def _age(seconds: float) -> str:
    seconds = max(0, round(seconds))
    return f"{seconds}s" if seconds < 120 else f"{seconds // 60} min"


def _calling_cell_source() -> str:
    """The source of the notebook cell that called ``InteractiveReport(...)``, if it was a cell.

    IPython registers each cell's code under a made-up file name, so a caller whose file
    does not exist on disk is a cell; its source is in ``linecache``.
    """
    filename = sys._getframe(2).f_code.co_filename  # 0: here, 1: __init__, 2: the caller
    if os.path.exists(filename):
        return ""
    return "".join(linecache.getlines(filename)).strip()


@dataclass
class _Run:
    """The latest run of one cell: what it displayed, and whether it failed."""
    source: str
    cell_id: str | None
    outputs: list = field(default_factory=list)
    failed: bool = False


class InteractiveReport:
    """Collect current-run displays against notebook cells, independent of autosave."""

    def __init__(self, notebook_path, shell=None):
        if shell is None:
            from IPython import get_ipython
            shell = get_ipython()
        if shell is None:
            raise RuntimeError("Interactive report capture requires an IPython kernel")
        previous = getattr(shell, _SESSION_ATTRIBUTE, None)
        if previous is not None:  # re-running the setup cell replaces the old session
            previous.close()
        self.notebook_path = Path(notebook_path)
        self.shell = shell
        # The cell that creates this session, and every cell above it, ran before recording
        # could start (the parameters, the imports ...), so they cannot be required to have run.
        self.created_in = _calling_cell_source()
        self.runs: dict[object, _Run] = {}
        self.active: _Run | None = None
        self.last_run_at = 0.0  # when the latest cell finished running (epoch seconds)
        self.original_publish = shell.display_pub.publish

        def publish(data, metadata=None, **kwargs):
            if self.active is not None:
                self.active.outputs.append(nbformat.v4.new_output(
                    "display_data", data=deepcopy(data), metadata=deepcopy(metadata or {})))
            return self.original_publish(data, metadata=metadata, **kwargs)

        shell.display_pub.publish = publish
        shell.events.register("pre_run_cell", self._before_cell)
        shell.events.register("post_run_cell", self._after_cell)
        setattr(shell, _SESSION_ATTRIBUTE, self)

    def _before_cell(self, info):
        source = info.raw_cell.strip()
        self.active = _Run(source=source, cell_id=getattr(info, "cell_id", None))
        # JupyterLab sends the cell's id with each execution. Keep the run under it, and also
        # under its source for notebooks whose saved ids do not match (a rerun replaces the earlier run).
        if self.active.cell_id:
            self.runs[self.active.cell_id] = self.active
        self.runs[("source", source)] = self.active

    def _after_cell(self, result):
        self.last_run_at = time.time()
        if self.active is not None:
            self.active.failed = bool(result.error_before_exec or result.error_in_exec)
        self.active = None

    def close(self):
        """Stop recording and restore the notebook's own display publisher."""
        self.shell.display_pub.publish = self.original_publish
        self.shell.events.unregister("pre_run_cell", self._before_cell)
        self.shell.events.unregister("post_run_cell", self._after_cell)
        if getattr(self.shell, _SESSION_ATTRIBUTE, None) is self:
            setattr(self.shell, _SESSION_ATTRIBUTE, None)

    def notebook(self, *, allow_partial: bool = False) -> nbformat.NotebookNode:
        """The saved notebook with the outputs recorded in this session attached to each cell."""
        notebook: nbformat.NotebookNode = nbformat.read(self.notebook_path, as_version=4)
        notebook.metadata.pop("papermill", None)
        code = [cell for cell in notebook.cells if cell.cell_type == "code" and cell.source.strip()]
        by_source = [cell.source.strip() for cell in code if cell.get("id") not in self.runs]  # no matching id
        if len(by_source) != len(set(by_source)):
            raise ValueError("Several cells have identical source and no cell id the kernel reported, so their "
                             "displays cannot be told apart; change one of them, or use JupyterLab, which "
                             "supplies cell ids")
        # Cells up to and including the one that created this session ran before recording began.
        before_session = -1
        if self.created_in:
            before_session = next((index for index, cell in enumerate(notebook.cells)
                                   if cell.cell_type == "code" and cell.source.strip() == self.created_in), -1)
        unrun, failed, count = [], [], 0
        for index, cell in enumerate(notebook.cells):
            if cell.cell_type != "code":
                continue
            cell.outputs, cell.execution_count = [], None
            if not cell.source.strip():
                continue
            run = self.runs.get(cell.get("id")) or self.runs.get(("source", cell.source.strip()))
            first_line = cell.source.strip().splitlines()[0][:50]
            if run is None:
                if index > before_session:
                    unrun.append(first_line)
                continue
            if run.source != cell.source.strip():
                raise ValueError(f"The saved notebook's cell starting {first_line!r} differs from what ran: it was "
                                 "edited and saved after it ran. Run the cell again. (Edits you have not saved "
                                 "cannot be seen from the kernel, so save the notebook before exporting.)")
            if run.failed:
                failed.append(first_line)
            count += 1
            cell.outputs, cell.execution_count = list(run.outputs), count
        if failed:  # only cells still in the notebook count; a stale failure from an edited cell does not
            raise ValueError("Cells with errors in this session: " + ", ".join(repr(name) for name in failed)
                             + ". Fix and rerun them before exporting")
        if unrun and not allow_partial:
            raise ValueError("Cells not run in this session: " + ", ".join(repr(name) for name in unrun)
                             + ". Run them, or export with allow_partial=True to preview what exists")
        return notebook

    def export_documents(self, notebook, destination: Path, report: TemplateReport, *, partial: bool) -> list[str]:
        """Turn the executed notebook into the report's files in ``destination``; returns what is missing.

        `write` and `export` both make the documents here. Override it in a subclass to change the files or their
        layout; call ``super()`` to start from the template's.
        """
        return export_notebook(notebook, destination, report, partial=partial)

    def write(self, report: TemplateReport, destination, *, allow_partial: bool = False) -> list[str]:
        """Write the report's files into ``destination`` and nothing else: no manifest, no publishing.

        This is how a run produces its report: the notebook's last cell calls it with
        ``OUTPUT_ROOT``, and the runner then seals and publishes what was written. Files of the same
        names already in the folder are replaced, so the cell may be run again; if the folder holds a
        complete run's manifest it is marked ``mixed``. The same checks
        as ``export`` apply: a failed cell, a cell that has not run, or a missing required part
        refuses the report. Returns what a partial report still lacks (empty when complete).
        """
        destination = Path(destination)
        missing = self.export_documents(self.notebook(allow_partial=allow_partial), destination, report, partial=allow_partial)
        # Files of a sealed run may have just been replaced, so the folder no longer holds exactly that run.
        mark_mixed(destination, "the report was rewritten by InteractiveReport.write")
        return missing

    def export(self, report: TemplateReport, *, project_root, allow_partial: bool = False, preview: bool = True) -> Path:
        """Write the report to ``<output_root>/<report id>/`` and preview its Markdown.

        Fails when the report is incomplete unless ``allow_partial`` is true, in which
        case what is missing is listed in the manifest and printed.
        """
        notebook = self.notebook(allow_partial=allow_partial)
        saved_at = self.notebook_path.stat().st_mtime
        stale = saved_at < self.last_run_at
        print(f"Read {self.notebook_path.name}, last saved {time.strftime('%H:%M:%S', time.localtime(saved_at))} "
              f"({_age(time.time() - saved_at)} ago); last cell ran {_age(time.time() - self.last_run_at)} ago.",
              file=sys.stderr)
        if stale:
            print("WARNING: the saved notebook is older than your last cell run. Edits to cells or Markdown made "
                  "since you last saved are not in this report; save (Cmd/Ctrl-S) and export again to include them.",
                  file=sys.stderr)
        project_root = Path(project_root).resolve()
        git = git_state(project_root)
        warn_if_unclean(git, "export")
        destination = output_directory(project_root, report)
        with tempfile.TemporaryDirectory(prefix="notebook-export-") as scratch_name:
            produced_dir = Path(scratch_name) / "report"
            missing = self.export_documents(notebook, produced_dir, report, partial=allow_partial)
            previous = read_manifest(destination)
            produced = publish_files(produced_dir, destination, previous)
            markdown = (destination / f"{report.slug}.md").read_text(encoding="utf-8")
        reason = "exported from an interactive session, not a fresh run from the top"
        if missing:
            reason += f"; partial, {len(missing)} required parts missing (listed under 'missing')"
        extras = unlisted_files(destination, produced)
        if extras:
            reason += f"; also holds files this export did not produce: {', '.join(extras)}"
        write_manifest(destination, {
            "schema_version": SCHEMA_VERSION, "kind": INTERACTIVE, "run_id": uuid.uuid4().hex,
            "created_at": datetime.now(timezone.utc).isoformat(), "status": MIXED, "mixed_reason": reason,
            "report_id": report.id, "git": git, "artifacts": produced, "missing": missing,
            "notebook": {"file": self.notebook_path.name, "saved_at": datetime.fromtimestamp(
                saved_at, timezone.utc).isoformat(), "older_than_last_run": stale}})
        print(f"Wrote {len(produced)} files to {destination}. Status: mixed ({reason}).", file=sys.stderr)
        if missing:
            print("Missing from this partial report:\n  - " + "\n  - ".join(missing), file=sys.stderr)
        if preview:
            self._preview(markdown, destination)
        return destination

    @staticmethod
    def _preview(markdown: str, destination: Path) -> None:
        """Show the report in the notebook, with its images embedded so they display."""
        from IPython.display import Markdown, display

        def embed(match):
            image = destination / match.group(1)
            if not image.is_file():
                return match.group(0)
            return f"]({'data:image/png;base64,' + base64.b64encode(image.read_bytes()).decode('ascii')})"

        display(Markdown(re.sub(r"\]\((media/[^)\s]+\.png)\)", embed, markdown)))
