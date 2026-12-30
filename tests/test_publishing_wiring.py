"""How this project plugs into the library's storage module, and that every command can open Google Drive."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from civic_notebook_tools.storage.guide import guide_location
from notebook_project.commands import COMMANDS, DATA, main
from notebook_project.config import load_report
from tests.publication_helpers import CONFIG, OFFICIAL, make_folder, project, run, with_config  # noqa: F401  (a fixture)

SOURCE = Path(__file__).resolve().parents[1] / "src" / "notebook_project"
# every module of this project that can open a location, or is run to do so
ENTRY_POINTS = ("cli", "commands", "compare", "publish_cli", "publishing", "reproduce", "runner", "storage.gdrive_google")


@pytest.mark.parametrize("module", ENTRY_POINTS)
def test_importing_an_entry_point_alone_lets_it_open_google_drive(module):
    """In a process of its own, so that nothing another test imported can have registered Drive for it."""
    assert (SOURCE / (module.replace(".", "/") + ".py")).is_file()
    check = f"""
import notebook_project.{module}
from civic_notebook_tools.storage import locations
for url in ("gdrive:abc", "https://drive.google.com/drive/folders/abc"):
    backend, ref = locations._backend(url)
    print(backend.__name__, ref)
"""
    done = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines() == ["notebook_project.storage.gdrive abc"] * 2


@pytest.mark.parametrize("group", ["publications", "data"])
def test_a_group_run_by_its_task_is_named_for_itself(group, capsys):
    with pytest.raises(SystemExit):
        main([group, "--help"])
    assert capsys.readouterr().out.startswith(f"usage: {group} [-h]")
    assert group in COMMANDS.groups


def test_a_publication_keeps_this_projects_generator(project, tmp_path):  # noqa: F811
    assert run(project, "push") == 0
    record = json.loads((tmp_path / "published" / "official" / "publication.json").read_text())
    assert record["generator"] == "notebook_project.storage/1"


def test_a_report_of_this_project_can_name_a_guide_location(project):  # noqa: F811
    config = with_config(project, OFFICIAL)
    config.write_text(config.read_text().replace("[reports.demo]\n", '[reports.demo]\nguide_location = "official"\n'))
    assert guide_location(config, "demo") == "official"
    assert load_report(project, "config/reports.toml", "demo").guide_location == "official"


def test_data_push_checks_the_table_of_input_sources_a_report_names(project, tmp_path, capsys):  # noqa: F811
    config = project / "config" / "reports.toml"
    config.write_text(CONFIG.replace("input_root", 'input_sources = "data/input_sources.csv"\ninput_root', 1))
    make_folder(project / "exports" / "demo", manifest_extra={"inputs": {"a.csv": "00"}})
    assert DATA.main(["--project-root", str(project), "--report", "demo", "push", "--to", str(tmp_path / "d"), "--yes"]) == 1
    assert "does not list data/input_sources.csv among its inputs" in capsys.readouterr().err
