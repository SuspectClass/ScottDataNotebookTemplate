"""The two forms of the report registry."""
import pytest

from notebook_project.config import load_report, load_reports

BODY = ('source = "x.py"\nslug = "{slug}"\ntitle = "T"\ninput_root = "data"\nrequired_templates = []\n')


def _write(tmp_path, text):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "reports.toml").write_text(text)
    return tmp_path


def test_a_report_is_a_table_named_by_its_id(tmp_path):
    root = _write(tmp_path, f"[reports.a]\n{BODY.format(slug='a')}\n[reports.b]\n{BODY.format(slug='b')}")
    assert [report.id for report in load_reports(root)] == ["a", "b"]
    assert load_report(root, report_id="b").slug == "b"


def test_the_list_form_a_capture_or_past_run_saved_is_still_read(tmp_path):
    root = _write(tmp_path, f'[[reports]]\nid = "a"\n{BODY.format(slug="a")}')
    assert load_report(root, report_id="a").slug == "a"


def test_duplicate_ids_are_rejected_in_the_list_form(tmp_path):
    entry = f'[[reports]]\nid = "a"\n{BODY.format(slug="a")}'
    with pytest.raises(ValueError, match="Duplicate"):
        load_reports(_write(tmp_path, entry + entry))


def test_a_table_that_names_another_id_is_rejected(tmp_path):
    root = _write(tmp_path, f'[reports.a]\nid = "b"\n{BODY.format(slug="a")}')
    with pytest.raises(ValueError, match="Report 'a' has a different id: 'b'"):
        load_reports(root)


def test_two_reports_cannot_share_an_output_slug(tmp_path):
    root = _write(tmp_path, f"[reports.a]\n{BODY.format(slug='same')}\n[reports.b]\n{BODY.format(slug='same')}")
    with pytest.raises(ValueError, match="Duplicate"):
        load_reports(root)
