"""Setup script: records which template commit every feature came from."""
from pathlib import Path
import shutil
import subprocess
import sys

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/setup_project.py"
ROOT = SCRIPT.parents[1]


def clone(tmp_path):
    project = tmp_path / "project"
    (project / "scripts").mkdir(parents=True)
    (project / "docs").mkdir()
    shutil.copy(SCRIPT, project / "scripts/setup_project.py")
    for name in ("pyproject.toml", "README.md", "AGENTS.md", "docs/FEATURES.md"):
        shutil.copy(ROOT / name, project / name)
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com", "PATH": "/usr/bin:/bin"}
    for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "template"],
                    ["remote", "add", "origin", "https://example.invalid/template.git"]):
        subprocess.run(["git", *command], cwd=project, check=True, env=env)
    commit = subprocess.run(["git", "rev-parse", "HEAD"], cwd=project, check=True, capture_output=True, text=True).stdout.strip()
    return project, commit


def run_setup(project):
    return subprocess.run([sys.executable, "scripts/setup_project.py", "--no-install", "--name", "My Analysis"],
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
