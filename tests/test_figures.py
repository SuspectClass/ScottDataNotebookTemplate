import pytest
from notebook_project.figures import FigureManager


def test_figure_identity_and_numbering(monkeypatch):
    import matplotlib.pyplot as plt
    payloads = []
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: payloads.append(payload))
    manager = FigureManager({"count": "Count of synthetic records"})
    fig, ax = plt.subplots()
    ax.set_title("Synthetic count")
    manager.render(fig, "count")
    assert ax.get_title() == "Figure 1. Synthetic count"
    assert payloads[0]["name"] == "count"
    with pytest.raises(ValueError):
        manager.render(fig, "count")
    with pytest.raises(ValueError):
        manager.render(fig, "no_alt")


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
        FigureManager({"a": "alt"}, dpi=dpi).render(_figure(), "a")
        assert round(_png_dpi(base64.b64decode(payloads[-1]["png"]))[0]) == dpi
    with pytest.raises(ValueError, match="dpi"):
        FigureManager({}, dpi=0)


def test_figure_export_dir_writes_numbered_and_unnumbered(monkeypatch, tmp_path):
    monkeypatch.setattr("notebook_project.figures.emit", lambda payload, **kwargs: None)
    manager = FigureManager({"a": "alt"}, export_dir=tmp_path / "out")
    manager.render(_figure(), "a")
    assert (tmp_path / "out" / "a.png").is_file()
    assert (tmp_path / "out" / "figures-unnumbered" / "a.png").is_file()
    assert (tmp_path / "out" / "a.png").read_bytes() != (tmp_path / "out" / "figures-unnumbered" / "a.png").read_bytes()
    assert round(_png_dpi((tmp_path / "out" / "a.png").read_bytes())[0]) == 180
    path = manager.save_unnumbered(_figure(), "asset")
    assert path.is_file() and path.parent.name == "figures-unnumbered"
    with pytest.raises(ValueError, match="Duplicate"):
        manager.save_unnumbered(_figure(), "asset")
    copy = manager.export_unnumbered("asset", tmp_path / "other" / "asset.png")
    assert copy.read_bytes() == path.read_bytes()
    with pytest.raises(FileNotFoundError):
        manager.export_unnumbered("missing", tmp_path / "x.png")


def test_figure_export_dir_is_validated(tmp_path):
    (tmp_path / "raw").mkdir()
    (tmp_path / "file").write_text("x")
    for bad in (tmp_path / ".snapshots" / "latest", tmp_path / "raw" / "figs", tmp_path / "file"):
        with pytest.raises(ValueError):
            FigureManager({}, export_dir=bad, protected_dirs=[tmp_path / "raw"])
    with pytest.raises(ValueError, match="export_dir"):
        FigureManager({}).save_unnumbered(_figure(), "a")
