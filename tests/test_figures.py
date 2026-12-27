import pytest
from notebook_project.figures import FigureManager


def test_figure_identity_and_numbering(monkeypatch):
    import matplotlib.pyplot as plt
    payloads = []
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: payloads.append(payload))
    manager = FigureManager()
    fig, ax = plt.subplots()
    ax.set_title("Synthetic count")
    manager.render(fig, "count", alt_text="Count of synthetic records")
    assert ax.get_title() == "Figure 1. Synthetic count"
    assert payloads[0]["name"] == "count"
    with pytest.raises(ValueError, match="Missing alt text"):
        manager.render(fig, "no_alt")


def test_alt_text_is_given_where_the_figure_is_rendered(monkeypatch):
    payloads = []
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: payloads.append(payload))
    manager = FigureManager()
    manager.render(_figure(), "inline", alt_text="Written beside the plot")
    assert payloads[0]["alt"] == "Written beside the plot"
    for blank in (None, "", "  "):
        with pytest.raises(ValueError, match="Missing alt text"):
            manager.render(_figure(), "inline", alt_text=blank)


def test_rerendering_a_figure_keeps_its_number_and_replaces_it(monkeypatch):
    payloads = []
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: payloads.append(payload))
    manager = FigureManager()
    for name in ("a", "b", "a", "a", "b"):  # a notebook run again, cell by cell, in any order
        fig = _figure()
        manager.render(fig, name, alt_text=name)
        number = {"a": 1, "b": 2}[name]
        assert fig.axes[0].get_title() == f"Figure {number}. Synthetic count"
    assert [p["name"] for p in payloads] == ["a", "b", "a", "a", "b"]  # the exporter rejects real duplicates


def _figure(title="Synthetic count"):
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots()
    ax.set_title(title)
    return fig


def _png_dpi(data):
    import io
    from PIL import Image
    return Image.open(io.BytesIO(data)).info.get("dpi")


def test_figure_payload_uses_configurable_dpi(monkeypatch):
    import base64
    payloads = []
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: payloads.append(payload))
    for dpi in (180, 100):
        FigureManager(dpi=dpi).render(_figure(), "a", alt_text="alt")
        assert round(_png_dpi(base64.b64decode(payloads[-1]["png"]))[0]) == dpi
    with pytest.raises(ValueError, match="dpi"):
        FigureManager(dpi=0)


def test_figure_export_dir_writes_numbered_and_unnumbered(monkeypatch, tmp_path):
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: None)
    manager = FigureManager(export_dir=tmp_path / "out")
    manager.render(_figure(), "a", alt_text="alt")
    assert (tmp_path / "out" / "a.png").is_file()
    assert (tmp_path / "out" / "figures-unnumbered" / "a.png").is_file()
    assert (tmp_path / "out" / "a.png").read_bytes() != (tmp_path / "out" / "figures-unnumbered" / "a.png").read_bytes()
    assert round(_png_dpi((tmp_path / "out" / "a.png").read_bytes())[0]) == 180
    path = manager.save_unnumbered(_figure(), "asset")
    assert path.is_file() and path.parent.name == "figures-unnumbered"
    assert manager.save_unnumbered(_figure(), "asset") == path  # rerunning replaces it
    copy = manager.export_unnumbered("asset", tmp_path / "other" / "asset.png")
    assert copy.read_bytes() == path.read_bytes()
    with pytest.raises(FileNotFoundError):
        manager.export_unnumbered("missing", tmp_path / "x.png")


def test_figure_export_dir_is_validated(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "file").write_text("x")
    for bad in (tmp_path / ".snapshots" / "latest", tmp_path / "raw" / "figs", tmp_path / "file"):
        with pytest.raises(ValueError):
            FigureManager(export_dir=bad, protected_dirs=[tmp_path / "raw"])
    with pytest.raises(ValueError, match="export_dir"):
        FigureManager().save_unnumbered(_figure(), "a")


@pytest.mark.parametrize("options, expected", [({}, b"notebook-report"), ({"software": "mine"}, b"mine"),
                                               ({"software": None}, b"Matplotlib version")])
def test_the_png_software_text_can_be_chosen(tmp_path, monkeypatch, options, expected):
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: None)
    FigureManager(export_dir=tmp_path / "out", **options).render(_figure(), "a", alt_text="alt")
    assert b"Software\x00" + expected in (tmp_path / "out" / "a.png").read_bytes()
