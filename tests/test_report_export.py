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
