"""Setup script: records which template commit every feature came from."""
from pathlib import Path
import shutil
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/setup_project.py"
ROOT = SCRIPT.parents[1]


HOSTED = ("scripts/bootstrap.sh", "scripts/bootstrap.py", "src/notebook_project/storage/bootstrap.py")


def clone(tmp_path, remote="https://example.invalid/template.git"):
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    (project / "docs").mkdir()
    (project / "src/notebook_project/storage").mkdir(parents=True)
    shutil.copy(SCRIPT, project / "scripts/setup_project.py")
    for name in ("pyproject.toml", "README.md", "README.project.md", "AGENTS.md", "AGENTS.project.md",
                 "docs/FEATURES.md", *HOSTED):
        shutil.copy(ROOT / name, project / name)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": "/usr/bin:/bin"}
    for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "template"],
                    ["remote", "add", "origin", remote]):
        subprocess.run(["git", *command], cwd=project, check=True, env=env)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, check=True, capture_output=True, text=True).stdout.strip()
    return project, commit


def run_setup(project, *extra):
    return subprocess.run([sys.executable, "scripts/setup_project.py", "--no-install", "--name", "My Analysis", *extra],
                          cwd=project, capture_output=True, text=True)


def test_setup_records_every_feature_at_the_clone_commit(tmp_path):
    project, commit = clone(tmp_path)
    result = run_setup(project)
    assert result.returncode == 0, result.stderr
    text = (project / "docs/VENDORED_FEATURES.md").read_text()
    assert "Template: https://example.invalid/template.git" in text
    for feature in ("registry", "runner", "kernel", "baselines", "exporter", "checks", "agent-instructions"):
        assert f"| {feature} | {commit} |" in text
        assert f"`{feature}`" in (ROOT / "docs/FEATURES.md").read_text()
    assert text.count("| none |") == (ROOT / "docs/FEATURES.md").read_text().count("\n| `")
    assert "not a clean checkout" not in text


def test_existing_record_is_not_overwritten(tmp_path):
    project, _ = clone(tmp_path)
    record = project / "docs/VENDORED_FEATURES.md"
    record.write_text("my own record\n")
    assert run_setup(project).returncode == 0
    assert record.read_text() == "my own record\n"


def test_setup_adopts_the_project_readme_and_agents_instructions(tmp_path):
    project, _ = clone(tmp_path)
    assert run_setup(project).returncode == 0
    readme = (project / "README.md").read_text()
    agents = (project / "AGENTS.md").read_text()
    # The clone's files are the project versions, with its name filled in.
    assert readme.startswith("# My Analysis\n") and "## Execute and export" in readme
    assert "Project: My Analysis." in agents and "## Notebook authorship" in agents
    # Nothing about maintaining the template survives, and the sources are gone.
    assert "What is template-only" not in readme and "Take a single feature" not in readme
    assert "Keep the template small" not in agents and "AGENTS.project.md" not in agents
    assert "<!--" not in agents and not (project / "README.project.md").exists() and not (project / "AGENTS.project.md").exists()


def test_rerunning_an_interrupted_setup_keeps_the_adopted_files(tmp_path):
    project, _ = clone(tmp_path)
    assert run_setup(project).returncode == 0
    adopted = (project / "README.md").read_text(), (project / "AGENTS.md").read_text()
    (project / ".project-setup.json").unlink()  # as if setup stopped before recording completion
    assert run_setup(project).returncode == 0
    assert ((project / "README.md").read_text(), (project / "AGENTS.md").read_text()) == adopted


def test_the_template_files_are_split_and_the_project_files_carry_no_template_rules():
    template_agents = (ROOT / "AGENTS.md").read_text()
    project_agents = (ROOT / "AGENTS.project.md").read_text()
    assert "AGENTS.project.md" in template_agents and "Keep the template small" in template_agents
    for text in ("Keep the template small", "In the template repository", "TEMPLATE MAINTAINERS", "PROJECT CONTEXT",
                 "rerun twice from preserved synthetic inputs", "copying, then generalizing"):
        assert text not in project_agents
    assert "Project: (project name)." in project_agents
    project_readme = (ROOT / "README.project.md").read_text()
    assert "Start a new project" not in project_readme and "<!--" not in project_readme


def test_setup_removes_the_template_only_tests_and_keeps_the_others(tmp_path):
    project, _ = clone(tmp_path)
    (project / "tests/template").mkdir(parents=True)
    (project / "tests/template/test_only_for_the_template.py").write_text("")
    (project / "tests/test_kept.py").write_text("")
    assert run_setup(project).returncode == 0
    assert not (project / "tests/template").exists()
    assert (project / "tests/test_kept.py").exists()
    pyproject = (project / "pyproject.toml").read_text()
    assert "update-expected" not in pyproject and "# template only" not in pyproject
    assert "check-static" in pyproject


def test_setup_refuses_a_clone_in_a_path_with_a_space(tmp_path):
    project, _ = clone(tmp_path)
    spaced = tmp_path / "my analysis"
    project.rename(spaced)
    result = run_setup(spaced)
    assert result.returncode != 0 and "path with a space" in result.stderr
    assert not (spaced / ".project-setup.json").exists()
    assert (spaced / "README.project.md").exists()  # nothing was changed


TEMPLATE = "SuspectClass/ScottDataNotebookTemplate"


def test_setup_points_the_hosted_scripts_at_the_clones_github_origin(tmp_path):
    for remote in ("https://github.com/me/analysis.git", "git@github.com:me/analysis.git"):
        project, _ = clone(tmp_path / remote.split(":")[0].replace("/", ""), remote)
        result = run_setup(project)
        assert result.returncode == 0, result.stderr
        for name in HOSTED:
            text = (project / name).read_text()
            assert "me/analysis" in text and TEMPLATE not in text, name
        assert "git tag reproduce-v1" in result.stdout


def test_setup_without_a_github_origin_leaves_the_scripts_and_says_so(tmp_path):
    project, _ = clone(tmp_path)  # origin is https://example.invalid/template.git
    result = run_setup(project)
    assert result.returncode == 0, result.stderr
    assert all(TEMPLATE in (project / name).read_text() for name in HOSTED)
    assert "still name the template" in result.stdout and "--repository" in result.stdout


def test_setup_takes_the_repository_from_the_option(tmp_path):
    project, _ = clone(tmp_path)
    assert run_setup(project, "--repository", "me/analysis").returncode == 0
    assert all("me/analysis" in (project / name).read_text() for name in HOSTED)
