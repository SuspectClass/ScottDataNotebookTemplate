"""`input_sources.csv`: where each input came from, checked against what a run read."""
import pytest

from notebook_project import input_sources
from notebook_project.input_sources import COLUMNS
from notebook_project.run_manifest import file_digest, read_manifest, write_manifest

TABLE = "data/input_sources.csv"


def sources_path(root):
    (root / "data").mkdir(exist_ok=True)
    return root / "data" / "input_sources.csv"


def write_rows(root, *rows):
    sources_path(root).write_text("\n".join([",".join(COLUMNS), *rows]) + "\n")


def row(name="parquet/a.parquet", digest="a" * 64, captured="2026-09-19T15:55:47+00:00", kind="", url="https://example.org/a"):
    values = {"source_file": name, "type": kind, "title": "A file", "publisher": "A publisher", "description": "What it is",
              "release": "Aug 2026", "download_url": url, "landing_url": "https://example.org", "captured_utc": captured,
              "capture_basis": "downloaded by hand", "processing": "", "license": "Public", "notes": "a note", "sha256": digest}
    assert list(values) == COLUMNS  # one value for every known column, in order
    return ",".join(values.values())


def test_the_rows_for_the_inputs_a_run_read_are_returned_and_other_rows_are_ignored(tmp_path):
    write_rows(tmp_path, row(), row("data/b.csv", "b" * 64))
    rows = input_sources.describe(tmp_path, {"parquet/a.parquet": "a" * 64}, TABLE)
    assert [r["source_file"] for r in rows] == ["parquet/a.parquet"] and rows[0]["release"] == "Aug 2026"


def test_the_manifest_gets_each_inputs_origin_but_not_its_hash_again(tmp_path):
    write_rows(tmp_path, row())
    out = tmp_path / "exports"
    out.mkdir()
    write_manifest(out, {"status": "complete", "inputs": {"parquet/a.parquet": "a" * 64}})
    input_sources.record(out, input_sources.describe(tmp_path, {"parquet/a.parquet": "a" * 64}, TABLE))
    manifest = read_manifest(out)
    assert manifest["status"] == "complete" and manifest["inputs"] == {"parquet/a.parquet": "a" * 64}
    assert manifest["input_sources"] == {"parquet/a.parquet": {
        "type": "stored", "title": "A file", "publisher": "A publisher", "description": "What it is", "release": "Aug 2026",
        "download_url": "https://example.org/a", "landing_url": "https://example.org",
        "captured_utc": "2026-09-19T15:55:47+00:00", "capture_basis": "downloaded by hand", "processing": "",
        "license": "Public", "notes": "a note"}}


def test_recording_without_a_manifest_is_an_error(tmp_path):
    with pytest.raises(RuntimeError, match="no manifest"):
        input_sources.record(tmp_path, [])


@pytest.mark.parametrize("rows, recorded, text", [
    (None, {"parquet/a.parquet": "a" * 64}, "is missing"),
    ([row()], {"parquet/other.parquet": "a" * 64}, "has no row for parquet/other.parquet"),
    ([row(digest="c" * 64)], {"parquet/a.parquet": "a" * 64}, "is not the file data/input_sources.csv describes"),
    ([row(digest="")], {"parquet/a.parquet": "a" * 64}, "no hash"),
    ([row(), row()], {"parquet/a.parquet": "a" * 64}, "two rows for parquet/a.parquet"),
    ([row(captured="2026-09-19T15:55:47")], {"parquet/a.parquet": "a" * 64}, "needs an offset"),
    ([row().replace("downloaded by hand", "")], {"parquet/a.parquet": "a" * 64}, "has no capture_basis"),
    ([row(captured="last Tuesday")], {"parquet/a.parquet": "a" * 64}, "not an ISO 8601 time"),
])
def test_problems_are_refused_with_what_to_do(tmp_path, rows, recorded, text):
    if rows is not None:
        write_rows(tmp_path, *rows)
    with pytest.raises(ValueError, match=text):
        input_sources.describe(tmp_path, recorded, TABLE)


def test_a_link_needs_an_https_download_url_and_other_types_are_refused(tmp_path):
    recorded = {"parquet/a.parquet": "a" * 64}
    write_rows(tmp_path, row(kind="link"))
    assert input_sources.describe(tmp_path, recorded, TABLE)[0]["type"] == "link"
    write_rows(tmp_path, row(kind="link", url=""))
    with pytest.raises(ValueError, match="is a link, so its download_url must be an https"):
        input_sources.describe(tmp_path, recorded, TABLE)
    write_rows(tmp_path, row(kind="link", url="http://example.org/a"))
    with pytest.raises(ValueError, match="must be an https"):
        input_sources.describe(tmp_path, recorded, TABLE)
    write_rows(tmp_path, row(kind="symlink"))
    with pytest.raises(ValueError, match="use stored or link"):
        input_sources.describe(tmp_path, recorded, TABLE)


def test_a_missing_required_column_is_refused(tmp_path):
    sources_path(tmp_path).write_text("source_file,url\nx,y\n")
    with pytest.raises(ValueError, match="lacks the required column.*capture_basis, sha256"):
        input_sources.load(tmp_path, TABLE)


def test_optional_columns_may_be_missing_and_unknown_ones_are_ignored_in_any_order(tmp_path):
    sources_path(tmp_path).write_text("sha256,my_own_column,capture_basis,source_file\n" + "a" * 64 + ",x,by hand,data/a.csv\n")
    rows = input_sources.load(tmp_path, TABLE)
    assert rows["data/a.csv"]["release"] == "" and "my_own_column" not in rows["data/a.csv"]
    assert input_sources.describe(tmp_path, {"data/a.csv": "a" * 64}, TABLE)[0]["capture_basis"] == "by hand"


@pytest.mark.parametrize("header", ["Capture_Basis", "download url", "sha256 ", "landing-url", "notess", "Type", "typ"])
def test_a_misspelled_column_is_refused_rather_than_ignored(tmp_path, header):
    sources_path(tmp_path).write_text(f"source_file,capture_basis,sha256,{header}\nx,y,z,w\n")
    with pytest.raises(ValueError, match="looks like a misspelling"):
        input_sources.load(tmp_path, TABLE)


def test_blank_download_details_are_allowed_for_a_file_made_by_hand(tmp_path):
    sources_path(tmp_path).write_text("source_file,capture_basis,sha256\ndata/b.csv,made by hand," + "b" * 64 + "\n")  # only the required columns
    assert input_sources.describe(tmp_path, {"data/b.csv": "b" * 64}, TABLE)[0]["download_url"] == ""


def test_the_table_is_listed_among_the_inputs_with_its_hash_and_needs_a_manifest(tmp_path):
    write_rows(tmp_path, row())
    out = tmp_path / "exports"
    out.mkdir()
    write_manifest(out, {"status": "unsealed", "inputs": {"parquet/a.parquet": "a" * 64}})
    input_sources.record_table_as_input(out, tmp_path, TABLE)
    assert read_manifest(out)["inputs"] == {"parquet/a.parquet": "a" * 64,
                                            "data/input_sources.csv": file_digest(sources_path(tmp_path))}
    with pytest.raises(RuntimeError, match="no manifest"):
        input_sources.record_table_as_input(tmp_path / "nowhere", tmp_path, TABLE)


# -- the list of inputs for the guide -------------------------------------------------------------------------------

def table(root, *rows):
    sources_path(root).write_text("\n".join([",".join(COLUMNS), *rows]) + "\n")


def full_row(name, **changes):
    values = {"source_file": name, "type": "", "title": "ICE detainer requests", "publisher": "Deportation Data Project",
              "description": "Records of ICE detainer requests", "release": "September 2026 processing",
              "download_url": "https://example.org/d.parquet", "landing_url": "https://example.org/page",
              "captured_utc": "2026-09-19T15:55:47+00:00", "capture_basis": "an internal basis", "processing": "",
              "license": "CC0 1.0", "notes": "an internal note", "sha256": "d" * 64, **changes}
    assert list(values) == COLUMNS
    return ",".join(values.values())


def test_the_guide_list_has_one_item_per_input_with_what_is_known_and_none_of_the_internal_columns(tmp_path):
    table(tmp_path, full_row("parquet/d.parquet"))
    assert input_sources.markdown_list(tmp_path, ["parquet/d.parquet"], TABLE) == (
        "- **ICE detainer requests** (`parquet/d.parquet`): Records of ICE detainer requests. "
        "Source: Deportation Data Project; September 2026 processing. "
        "Obtained on 2026-09-19. Links: [download](https://example.org/d.parquet), [source page](https://example.org/page). "
        "Terms: CC0 1.0.")
    assert "internal" not in input_sources.markdown_list(tmp_path, ["parquet/d.parquet"], TABLE) and "ddd" not in input_sources.markdown_list(tmp_path, ["parquet/d.parquet"], TABLE)


def test_blank_columns_are_left_out_and_processing_is_said_when_there_is_some(tmp_path):
    table(tmp_path, full_row("data/m.csv", title="", publisher="", release="", description="", download_url="", landing_url="",
                             captured_utc="", license="", processing="Edited by hand"))
    assert input_sources.markdown_list(tmp_path, ["data/m.csv"], TABLE) == "- `data/m.csv`: Processing: Edited by hand."


def test_items_are_sorted_by_title_and_an_input_with_no_row_is_listed_as_such(tmp_path):
    table(tmp_path, full_row("b.csv", title="Zebra file"), full_row("a.csv", title="alpha file"))
    items = input_sources.markdown_list(tmp_path, ["b.csv", "missing.csv", "a.csv"], TABLE).splitlines()
    assert [line.split("`")[1] if line.startswith("- `") else line.split("**")[1] for line in items] == ["alpha file", "missing.csv", "Zebra file"]  # by title, or by name when there is none
    assert items[1] == "- `missing.csv`: no entry in `data/input_sources.csv` says where it came from."


def test_a_description_that_already_ends_in_a_full_stop_does_not_get_a_second(tmp_path):
    table(tmp_path, full_row("a.csv", description="Already a sentence.", release="", publisher="", download_url="",
                             landing_url="", captured_utc="", license=""))
    assert input_sources.markdown_list(tmp_path, ["a.csv"], TABLE) == "- **ICE detainer requests** (`a.csv`): Already a sentence."


def test_links_are_listed_without_a_date_when_none_was_recorded(tmp_path):
    table(tmp_path, full_row("a.csv", captured_utc="", description="", publisher="", release="", license="", landing_url=""))
    assert input_sources.markdown_list(tmp_path, ["a.csv"], TABLE) == "- **ICE detainer requests** (`a.csv`): Links: [download](https://example.org/d.parquet)."
