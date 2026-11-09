"""Portable named figure outputs and shared readable plotting defaults."""
import base64
import io
import re
import matplotlib.pyplot as plt
from .config import safe_name
from .report_display import emit


def configure_style() -> None:
    plt.rcParams.update({"figure.figsize": (7, 3.6), "font.size": 11,
                         "axes.spines.top": False, "axes.spines.right": False,
                         "figure.facecolor": "white", "savefig.facecolor": "white"})


class FigureManager:
    def __init__(self, alt_text: dict[str, str], *, number_figures: bool = True):
        self.number_figures = number_figures
        self.number = 0
        self.alt_text = alt_text
        self.names: set[str] = set()

    def render(self, fig, name: str) -> None:
        safe_name(name)
        if name in self.names or not self.alt_text.get(name, "").strip():
            raise ValueError(f"Duplicate figure or missing alt text: {name}")
        # Adapted from deportation.report_figures / flock.plots FigureManager.
        if self.number_figures:
            title_artist = fig._suptitle or next(
                (axis.title for axis in fig.axes if axis.get_title()), None)
            if title_artist is None:
                raise ValueError(f"Figure {name!r} has no title to number")
            self.number += 1
            title = re.sub(r"^Figure\s+\d+\.\s*", "", title_artist.get_text())
            title_artist.set_text(f"Figure {self.number}. {title}")
        self.names.add(name)
        stream = io.BytesIO()
        fig.savefig(stream, format="png", dpi=140, bbox_inches="tight", metadata={"Software": "notebook-report"})
        encoded = base64.b64encode(stream.getvalue()).decode("ascii")
        emit({"kind": "figure", "name": name, "alt": self.alt_text[name], "png": encoded}, **{"image/png": encoded})
        plt.close(fig)
