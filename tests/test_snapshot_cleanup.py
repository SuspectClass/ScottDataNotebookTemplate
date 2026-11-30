"""Retention checks for destructive snapshot cleanup."""

import json
import os
from pathlib import Path

from notebook_project.snapshot_adapter import SnapshotAdapter


class LocalRunner(SnapshotAdapter):
    def __init__(self, root):
        self.root = root

    @property
    def baseline_root(self):
        return self.root


def capture(root, index):
    path = root / f"snapshot-{index}"
    path.mkdir()
    (path / "manifest.json").write_text(json.dumps({
        "captured_at_utc": f"2026-11-{index + 1:02}T00:00:00+00:00",
    }))
    (path / "executed.ipynb").write_text("notebook")
    os.utime(path / "manifest.json", (1_000_000 + index, 1_000_000 + index))  # newer index = newer capture
    return path


def test_cleanup_retains_latest_five_and_pointer_targets(tmp_path):
    snapshots = [capture(tmp_path, i) for i in range(10)]
    for name, index in (("accepted", 0), ("latest", 1)):
        (tmp_path / name).symlink_to(snapshots[index].name)
    unrelated = tmp_path / "unfinished"
    unrelated.mkdir()
    (tmp_path / "review.html").write_text("review")
    outside = tmp_path.parent / f"{tmp_path.name}-external"
    outside.mkdir()
    (tmp_path / "external").symlink_to(outside)
    runner = LocalRunner(tmp_path)
    preview = runner.cleanup(dry_run=True)
    assert {Path(p).name for p in preview["removed"]} == {"snapshot-2", "snapshot-3", "snapshot-4"}
    assert all(p.exists() for p in snapshots)
    result = runner.cleanup(dry_run=False)
    assert result["removed"] == preview["removed"]
    assert all(p.exists() == (i not in (2, 3, 4)) for i, p in enumerate(snapshots))
    assert unrelated.exists() and outside.exists()
    assert (tmp_path / "external").is_symlink()
    assert (tmp_path / "review.html").exists()
    assert runner.cleanup()["removed"] == []


def test_cleanup_never_reads_manifest_contents(tmp_path):
    snapshots = [capture(tmp_path, i) for i in range(7)]
    (snapshots[0] / "manifest.json").write_text("not json")  # an old capture in a layout nothing reads any more
    (snapshots[1] / "manifest.json").write_text("{}")
    os.utime(snapshots[0] / "manifest.json", (1_000_000, 1_000_000))
    os.utime(snapshots[1] / "manifest.json", (1_000_001, 1_000_001))
    result = LocalRunner(tmp_path).cleanup(dry_run=False)
    assert {Path(p).name for p in result["removed"]} == {"snapshot-0", "snapshot-1"}
    assert not snapshots[0].exists() and snapshots[2].exists()


def test_order_is_the_manifests_modification_time_not_its_name(tmp_path):
    older, newer = capture(tmp_path, 5), capture(tmp_path, 1)  # names say the other way round
    os.utime(older / "manifest.json", (1_000_000, 1_000_000))
    os.utime(newer / "manifest.json", (2_000_000, 2_000_000))
    assert LocalRunner(tmp_path).cleanup(keep=1)["removed"] == [str(older.resolve())]


def test_every_reason_a_capture_is_kept_is_reported(tmp_path):
    old, new = capture(tmp_path, 0), capture(tmp_path, 1)
    (tmp_path / "accepted").symlink_to(new.name)
    (tmp_path / "latest").symlink_to(new.name)
    result = LocalRunner(tmp_path).cleanup(keep=1, protect=(new / "executed.ipynb",))  # a path inside the capture
    assert result["kept_because"] == {
        str(new.resolve()): "named on the command line; target of the accepted and latest links; one of the newest 1"}
    assert result["removed"] == [str(old.resolve())]


def test_directories_without_a_manifest_are_reported_and_left_alone(tmp_path):
    capture(tmp_path, 0)
    (tmp_path / "unfinished").mkdir()
    (tmp_path / ".snapshot-work-abc").mkdir()  # a capture in progress
    result = LocalRunner(tmp_path).cleanup(keep=0, dry_run=False)
    assert result["without_manifest"] == [str((tmp_path / "unfinished").resolve())]
    assert (tmp_path / "unfinished").exists() and (tmp_path / ".snapshot-work-abc").exists()


def test_missing_root_is_noop(tmp_path):
    assert LocalRunner(tmp_path / "missing").cleanup()["removed"] == []
