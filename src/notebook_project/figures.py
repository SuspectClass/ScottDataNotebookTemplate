"""Portable named figure outputs and shared readable plotting defaults."""
import base64
import io
from pathlib import Path
import re
import shutil
import matplotlib.pyplot as plt
from .config import safe_name
from .report_display import emit
from .run_manifest import mark_mixed


def configure_style() -> None:
    plt.rcParams.update({"figure.figsize": (7, 3.6), "font.size": 11,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "figure.facecolor": "white", "savefig.facecolor": "white"})


class FigureManager:
    """Number, display and close notebook figures; optionally write PNGs immediately.

    The saved notebook payload (at ``dpi``) is what the exporter publishes. With
    ``export_dir`` each figure is also written at once as ``<name>.png`` (numbered
    title) plus an unnumbered copy in ``figures-unnumbered/``. Output goes only to
    that directory: it must not be inside ``.snapshots`` or any ``protected_dirs``
    (give raw-input roots there).
    """

    def __init__(self, *, number_figures: bool = True,
                 export_dir=None, dpi: int = 180, protected_dirs=(), software: str | None = "notebook-report"):
        if not dpi > 0:
            raise ValueError(f"dpi must be positive: {dpi!r}")
        self.number_figures = number_figures
        self.number = 0  # the highest figure number handed out
        self.numbers: dict[str, int] = {}
        self.names: set[str] = set()
        self.dpi = dpi
        # The PNG files' `Software` text: a fixed one, so a matplotlib upgrade alone changes no bytes; None keeps
        # matplotlib's own.
        self.metadata = None if software is None else {"Software": software}
        self.export_dir = None if export_dir is None else _checked_directory(Path(export_dir), protected_dirs)
        self.unnumbered_dir = None if self.export_dir is None else self.export_dir / "figures-unnumbered"

    def _save(self, fig, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=self.dpi, bbox_inches="tight", metadata=self.metadata)
        # A figure written outside a full run means the directory is no longer one run's output.
        if self.export_dir is not None:
            mark_mixed(self.export_dir, f"figure written by the figure manager: {path.name}")

    def render(self, fig, name: str, alt_text: str | None = None) -> None:
        """Number and display ``fig`` under ``name``; ``alt_text`` describes it and is required."""
        safe_name(name)
        description = alt_text or ""
        if not description.strip():
            raise ValueError(f"Missing alt text for figure {name!r}")
        # Adapted from deportation.report_figures / flock.plots FigureManager.
        if self.number_figures:
            title_artist = fig._suptitle or next(
                (axis.title for axis in fig.axes if axis.get_title()), None)
            if title_artist is None:
                raise ValueError(f"Figure {name!r} has no title to number")
            title = re.sub(r"^Figure\s+\d+\.\s*", "", title_artist.get_text())
            if self.unnumbered_dir is not None:
                title_artist.set_text(title)
                self._save(fig, self.unnumbered_dir / f"{name}.png")
            # Rendering a name again (rerunning its cell) replaces it and keeps its number.
            if name not in self.numbers:
                self.number += 1
                self.numbers[name] = self.number
            title_artist.set_text(f"Figure {self.numbers[name]}. {title}")
        self.names.add(name)
        if self.export_dir is not None:
            self._save(fig, self.export_dir / f"{name}.png")
        stream = io.BytesIO()
        fig.savefig(stream, format="png", dpi=self.dpi, bbox_inches="tight", metadata=self.metadata)
        encoded = base64.b64encode(stream.getvalue()).decode("ascii")
        emit({"kind": "figure", "name": name, "alt": description, "png": encoded}, **{"image/png": encoded})
        plt.close(fig)

    def _unnumbered_path(self, name: str, caller: str) -> Path:
        safe_name(name)
        if self.unnumbered_dir is None:
            raise ValueError(f"{caller} requires export_dir")
        return self.unnumbered_dir / f"{name}.png"

    def save_unnumbered(self, fig, name: str) -> Path:
        """Save a reusable figure asset outside the report flow (requires ``export_dir``)."""
        path = self._unnumbered_path(name, "save_unnumbered")
        self._save(fig, path)
        self.names.add(name)
        plt.close(fig)
        return path

    def export_unnumbered(self, name: str, destination: str | Path) -> Path:
        """Copy an already saved unnumbered figure to another publication tree."""
        source = self._unnumbered_path(name, "export_unnumbered")
        if not source.is_file():
            raise FileNotFoundError(f"Figure has not been rendered: {source}")
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        return destination


def _checked_directory(path: Path, protected_dirs) -> Path:
    resolved = path.resolve()
    if ".snapshots" in resolved.parts:
        raise ValueError(f"Figures must not be written inside .snapshots: {path}")
    for protected in map(Path, protected_dirs):
        root = protected.resolve()
        if resolved == root or root in resolved.parents:
            raise ValueError(f"Figures must not be written inside protected directory {protected}")
    if resolved.exists() and not resolved.is_dir():
        raise ValueError(f"Figure export path is not a directory: {path}")
    return resolved
