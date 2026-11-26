import nbformat
import pytest
from notebook_project.report_export import export_report
from notebook_project.report_display import MIME, ReportDisplay, table
from notebook_project.figures import FigureManager


def test_saved_export_filters_and_artifacts(executed, report, tmp_path):
    destination = tmp_path / "report with spaces"
    export_report(executed, destination, report)
    text = (destination / f"{report.slug}.md").read_text()
    assert "Rendered overview" in text
    assert "PRIVATE_" not in text and "{value}" not in text and "render()" not in text
    assert all((destination / name).is_file() for name in report.required_artifacts)
    for name, alt in report.figures.items():
        assert alt in text and f"media/{name}.png" in text
    with pytest.raises(FileExistsError):
        export_report(executed, destination, report)


@pytest.mark.parametrize("fault", ["missing_rendering", "duplicate_output", "unexecuted", "error_output"])
def test_export_fails_for_incomplete_notebook(executed, report, tmp_path, fault):
    nb = nbformat.read(executed, as_version=4)
    code = next(c for c in nb.cells if c.cell_type == "code")
    if fault == "missing_rendering":
        code.outputs = []
    elif fault == "duplicate_output":
        code.outputs.append(code.outputs[0])
    elif fault == "unexecuted":
        code.execution_count = None
    else:
        code.outputs = [nbformat.v4.new_output("error", ename="ValueError", evalue="bad", traceback=[])]
    nbformat.write(nb, executed)
    with pytest.raises(ValueError):
        export_report(executed, tmp_path / "bad", report)


def test_missing_pandoc(monkeypatch, executed, report, tmp_path):
    monkeypatch.setattr("notebook_project.report_export.shutil.which", lambda _: None)
    with pytest.raises(RuntimeError, match="Pandoc"):
        export_report(executed, tmp_path / "absent", report)


def test_table_escaping_and_caption_counter(monkeypatch):
    import pandas as pd
    payloads = []
    monkeypatch.setattr("notebook_project.report_display.emit", lambda payload, **kwargs: payloads.append(payload))
    table(pd.DataFrame({"Label": ["A|B", "line\nbreak", None]}), "escape_test")
    assert "A\\|B" in payloads[0]["text"]
    assert "line<br>break" in payloads[0]["text"]
    assert "Unavailable" in payloads[0]["text"]
    display = ReportDisplay()
    display.display_table(pd.DataFrame({"n": [1]}), "One", "one")
    display.display_table(pd.DataFrame({"n": [2]}), "Two", "two")
    assert "Table 1." in payloads[1]["text"] and "Table 2." in payloads[3]["text"]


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


def test_internal_identified_output_is_excluded(executed, report, tmp_path):
    nb = nbformat.read(executed, as_version=4)
    cell = nbformat.v4.new_code_cell("internal()", execution_count=5, metadata={"tags": ["report_internal"]})
    cell.outputs = [nbformat.v4.new_output("display_data", data={MIME: {"kind": "markdown", "name": "private", "text": "PRIVATE_IDENTIFIED"}})]
    nb.cells.append(cell)
    nbformat.write(nb, executed)
    export_report(executed, tmp_path / "filtered", report)
    assert "PRIVATE_IDENTIFIED" not in (tmp_path / "filtered" / f"{report.slug}.md").read_text()


@pytest.mark.parametrize('fault', ['missing', 'duplicate', 'unknown'])
def test_guide_sections_fail_closed(executed, report, tmp_path, fault):
    nb = nbformat.read(executed, as_version=4)
    cell = next(c for c in nb.cells if c.cell_type == 'code' and c.outputs and c.outputs[0].get('data', {}).get(MIME, {}).get('kind') == 'guide')
    if fault == 'missing':
        cell.outputs = []
    elif fault == 'duplicate':
        cell.outputs.append(cell.outputs[0])
    else:
        cell.outputs[0].data[MIME]['name'] = '99-unexpected'
    nbformat.write(nb, executed)
    with pytest.raises(ValueError, match='guide'):
        export_report(executed, tmp_path / 'bad-guide', report)


def test_guide_is_separate_and_ordered(executed, report, tmp_path):
    nb = nbformat.read(executed, as_version=4)
    nb.cells.reverse()
    nbformat.write(nb, executed)
    destination = tmp_path / 'separate'
    export_report(executed, destination, report)
    main = (destination / f'{report.slug}.md').read_text()
    guide = (destination / f'{report.slug}-data-and-methods.md').read_text()
    assert 'Guide detail' not in main
    assert [guide.index(name) for name in report.guide_sections] == sorted(guide.index(name) for name in report.guide_sections)


def _document(path):
    import zipfile
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as archive:
        return ET.fromstring(archive.read("word/document.xml"))


W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
WP = "{http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing}"


def _paragraph_styles(root):
    return [(p.find(f"{W}pPr/{W}pStyle").get(f"{W}val") if p.find(f"{W}pPr/{W}pStyle") is not None else None,
             "".join(t.text or "" for t in p.iter(f"{W}t"))) for p in root.iter(f"{W}p")]


def test_docx_finishing_for_report_and_guide(executed, report, tmp_path):
    destination = tmp_path / "docx"
    export_report(executed, destination, report)
    guide_text = (destination / f"{report.slug}-data-and-methods.md").read_text()
    assert guide_text.startswith("# Test guide title\n")
    guide = _document(destination / f"{report.slug}-data-and-methods.docx")
    titles = [text for style, text in _paragraph_styles(guide) if style == "Title"]
    assert titles == ["Test guide title"]
    assert not any(style and style.startswith("Heading") and text == "Test guide title"
                   for style, text in _paragraph_styles(guide))
    main = _document(destination / f"{report.slug}.docx")
    for root in (main, guide):
        rows = list(root.iter(f"{W}tr"))
        assert all(row.find(f"{W}trPr/{W}cantSplit") is not None for row in rows)
    assert list(main.iter(f"{W}tr"))
    described = {d.get("descr") for d in main.iter(f"{WP}docPr")}
    assert described == set(report.figures.values())
    styles = {style for style, _ in _paragraph_styles(main)}
    assert "ImageCaption" not in styles and "CaptionedFigure" not in styles
    assert "](media/" in (destination / f"{report.slug}.md").read_text()


def test_guide_without_title_is_rejected(executed, report, tmp_path):
    nb = nbformat.read(executed, as_version=4)
    for cell in nb.cells:
        for output in cell.get("outputs", []):
            payload = output.get("data", {}).get(MIME)
            if payload and payload["kind"] == "guide":
                payload["text"] = payload["text"].replace("# Test guide title", "Untitled")
    nbformat.write(nb, executed)
    with pytest.raises(ValueError, match="document title"):
        export_report(executed, tmp_path / "untitled", report)


@pytest.fixture
def emitted(monkeypatch):
    payloads = []
    monkeypatch.setattr("notebook_project.report_display.emit", lambda payload, **kwargs: payloads.append(payload))
    monkeypatch.setattr("notebook_project.report_display.display", lambda *args, **kwargs: payloads.append({"kind": "notebook-only"}))
    return payloads


def test_named_preview_is_published_with_full_export_note(emitted):
    import pandas as pd
    frame = pd.DataFrame({"a": range(5), "b": list("vwxyz")})
    ReportDisplay().preview_table(frame, "Sample", limit=2, columns=["a"], name="sample", export_name="tables/all.tsv")
    kinds = [(p["kind"], p["name"]) for p in emitted]
    assert kinds == [("markdown", "caption_sample"), ("table", "sample"), ("markdown", "sample-note")]
    assert "Table 1. Sample" in emitted[0]["text"]
    assert emitted[1]["tsv"] == "a\n0\n1\n"
    assert "Showing 2 of 5 rows" in emitted[2]["text"] and "`tables/all.tsv`" in emitted[2]["text"]


def test_named_preview_has_no_note_when_complete(emitted):
    import pandas as pd
    ReportDisplay().preview_table(pd.DataFrame({"a": [1]}), "Whole", name="whole")
    assert [p["name"] for p in emitted] == ["caption_whole", "whole"]


def test_unnamed_preview_is_never_published(emitted):
    import pandas as pd
    ReportDisplay().preview_table(pd.DataFrame({"a": range(30)}), "Sample", export_name="x.tsv")
    assert emitted and all(p["kind"] == "notebook-only" for p in emitted)


def test_styler_table_keeps_formatting_and_escapes(emitted):
    import pandas as pd
    frame = pd.DataFrame({"Label": ["A|B", None], "Share": [0.5, 0.25]})
    styled = frame.style.hide(axis="index").format({"Share": "{:.0%}"}, na_rep="Unavailable").set_caption("Shares")
    table(styled, "styled")
    text = emitted[0]["text"]
    assert text.splitlines()[0] == "| Label | Share |"
    assert "| A\\|B | 50% |" in text and "| Unavailable | 25% |" in text
    assert text.splitlines()[-1] == ": Shares"
    assert "<style" not in text and "<td" not in text
    assert emitted[0]["tsv"] == "Label\tShare\nA|B\t0.5\nUnavailable\t0.25\n"


def test_styler_display_table_numbers_caption_and_rejects_own_caption(emitted):
    import pandas as pd
    display = ReportDisplay()
    display.display_table(pd.DataFrame({"n": [1]}).style.hide(axis="index"), "Counts", "counts")
    assert "Table 1. Counts" in emitted[0]["text"]
    assert ": " not in emitted[1]["text"].splitlines()[-1]
    with pytest.raises(ValueError, match="caption"):
        display.display_table(pd.DataFrame({"n": [1]}).style.set_caption("Own"), "Counts", "again")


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



def test_styler_structures_and_escapes(emitted):
    import pandas as pd
    rows = pd.MultiIndex.from_tuples([("a", "x"), ("a", "y")], names=["i", "j"])
    cols = pd.MultiIndex.from_tuples([("c", "d"), ("c", "e")])
    table(pd.DataFrame([[1, 2], [3, 4]], index=rows, columns=cols).style, "multi")
    assert emitted[-1]["text"].splitlines() == [
        "| i | j | c / d | c / e |", "| --- | --- | --- | --- |", "| a | x | 1 | 2 |", "| a | y | 3 | 4 |"]
    table(pd.DataFrame({"a": [r"x\|y"], "b": [1]}).style.hide(axis="columns"), "odd")
    assert emitted[-1]["text"].splitlines()[2] == "| 0 | x\\\\\\|y | 1 |"
    table(pd.DataFrame({"a": [1], "b": [2]}).style.hide(["b"], axis="columns").hide(axis="index"), "hidden")
    assert emitted[-1]["text"].splitlines() == ["| a |", "| --- |", "| 1 |"]


def test_styler_rejects_newlines_and_empty(emitted):
    import pandas as pd
    for frame in (pd.DataFrame({"a": ["x\ny", "z"], "b": [1, 2]}), pd.DataFrame({"a": ["x\ny"]})):
        with pytest.raises(ValueError, match="newlines"):
            table(frame.style, "bad")
    with pytest.raises(ValueError, match="no rows"):
        table(pd.DataFrame().style, "empty")
