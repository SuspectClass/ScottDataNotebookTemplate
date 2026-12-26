"""Parameter defaults live in the notebook; the registry only says what differs."""
import pytest
from notebook_project.config import Registry, TemplateReport, safe_name, effective_parameters, notebook_parameters


def _project(tmp_path, cell='VALUE = 1\nOTHER = "a"\nPROJECT_ROOT = ".."'):
    (tmp_path / "notebooks").mkdir()
    (tmp_path / "notebooks" / "r.py").write_text(f'# %% tags=["parameters"]\n{cell}\n')
    return tmp_path


def _report(**fields):
    return TemplateReport(id="r", source="notebooks/r.py", slug="r", title="R", input_root="data",
                  required_templates=[], **fields)


def test_the_notebook_gives_the_defaults_and_each_level_overrides_the_one_before(tmp_path):
    root = _project(tmp_path)
    report = _report(parameters={"VALUE": 2, "OTHER": "b"})
    assert effective_parameters(root, _report()) == {"VALUE": 1, "OTHER": "a"}  # reserved names are not parameters
    assert effective_parameters(root, report) == {"VALUE": 2, "OTHER": "b"}
    assert effective_parameters(root, report, {"VALUE": 4}) == {"VALUE": 4, "OTHER": "b"}


@pytest.mark.parametrize("where", ["report", "run"])
def test_a_name_the_notebook_does_not_have_is_rejected_at_every_level(tmp_path, where):
    root = _project(tmp_path)
    typo = {"VALU": 1}
    report = _report(parameters=typo if where == "report" else {})
    with pytest.raises(ValueError, match="does not have: VALU"):
        effective_parameters(root, report, typo if where == "run" else None)


def test_a_reserved_name_is_not_configurable(tmp_path):
    with pytest.raises(ValueError, match="does not have: PROJECT_ROOT"):
        effective_parameters(_project(tmp_path), _report(parameters={"PROJECT_ROOT": "x"}))


def test_a_notebook_default_must_be_a_literal(tmp_path):
    with pytest.raises(ValueError, match="literals"):
        notebook_parameters(_project(tmp_path, "VALUE = len('abc')") / "notebooks" / "r.py")


def test_a_notebook_needs_exactly_one_parameters_cell(tmp_path):
    root = _project(tmp_path)
    (root / "notebooks" / "r.py").write_text("# %%\nVALUE = 1\n")
    with pytest.raises(ValueError, match="exactly one code cell tagged 'parameters'"):
        notebook_parameters(root / "notebooks" / "r.py")


def test_slugs_are_checked_unique_and_the_rule_can_be_changed(tmp_path):
    def entry(report_id, slug):
        return (f'[[reports]]\nid = "{report_id}"\nsource = "r.py"\nslug = "{slug}"\ntitle = "R"\n'
                'input_root = "data"\nrequired_templates = []\n')

    class UpperSlugs(Registry):
        def check_slug(self, slug):
            safe_name(slug.lower())

    (tmp_path / "config").mkdir()
    registry_file = tmp_path / "config" / "reports.toml"
    registry_file.write_text(entry("one", "ONE"))
    with pytest.raises(ValueError, match="Unsafe"):
        Registry(tmp_path).reports()
    assert UpperSlugs(tmp_path).report("one").report_files == ["ONE.md", "ONE.docx"]
    registry_file.write_text(entry("one", "same") + entry("two", "same"))
    with pytest.raises(ValueError, match="Duplicate report output slug"):
        Registry(tmp_path).reports()
