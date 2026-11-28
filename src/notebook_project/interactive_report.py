import nbformat


class InteractiveReport:
    """Collect current-run displays against source cells, independent of autosave."""

    def __init__(self, notebook_path):
        from IPython import get_ipython
        from copy import deepcopy

        self.shell = get_ipython()
        if self.shell is None:
            raise RuntimeError("Interactive report capture requires an IPython kernel")
        previous = getattr(self.shell, "_flock_report_capture", None)
        if previous is not None:
            previous.close()
        self.notebook = nbformat.read(notebook_path, as_version=4)
        self.notebook.metadata.pop("papermill", None)
        for cell in self.notebook.cells:
            if cell.cell_type == "code":
                cell.outputs = []
        self.outputs: dict[str, list[nbformat.NotebookNode]] = {}
        self.failed_cells: set[str] = set()
        self.active_cell_source: str | None = None
        self.original_publish = self.shell.display_pub.publish

        def publish(data, metadata=None, **kwargs):
            source = self.shell.history_manager.input_hist_raw[-1].strip()
            self.outputs.setdefault(source, []).append(nbformat.v4.new_output(
                "display_data", data=deepcopy(data), metadata=deepcopy(metadata or {})))
            return self.original_publish(data, metadata=metadata, **kwargs)

        self.shell.display_pub.publish = publish
        self.shell.events.register("pre_run_cell", self._before_cell)
        self.shell.events.register("post_run_cell", self._after_cell)
        self.shell._flock_report_capture = self

    def _before_cell(self, info):
        self.active_cell_source = info.raw_cell.strip()
        self.outputs[self.active_cell_source] = []

    def _after_cell(self, result):
        source = (self.active_cell_source or "").strip()
        if result.error_before_exec or result.error_in_exec:
            self.failed_cells.add(source)
        else:
            self.failed_cells.discard(source)
        self.active_cell_source = None

    def close(self):
        self.shell.display_pub.publish = self.original_publish
        self.shell.events.unregister("pre_run_cell", self._before_cell)
        self.shell.events.unregister("post_run_cell", self._after_cell)
        self.shell._flock_report_capture = None

    def write(self, output_dir):
        if self.failed_cells:
            raise ValueError(
                "Interactive run contains cell errors; rerun the failed cells before exporting"
            )
        for cell in self.notebook.cells:
            if cell.cell_type == "code":
                cell.outputs = self.outputs.get(cell.source.strip(), [])
        return _write_report(self.notebook, output_dir)


def _write_report(notebook, output_dir):
    """Placeholder so this module imports; the next commits replace it with the exporter."""
    raise NotImplementedError
