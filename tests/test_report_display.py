import pytest
from notebook_project.report_display import ReportDisplay, table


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


def test_rerunning_a_table_cell_keeps_its_number(emitted):
    import pandas as pd
    display = ReportDisplay()
    frame = pd.DataFrame({"a": [1]})
    for name in ("first", "second", "first", "second", "third"):
        display.display_table(frame, name.title(), name)
    captions = [p["text"] for p in emitted if p["kind"] == "markdown"]
    assert captions == ["**Table 1. First**", "**Table 2. Second**", "**Table 1. First**",
                        "**Table 2. Second**", "**Table 3. Third**"]
