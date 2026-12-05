"""The .unredacted marker: inputs under a marked directory are found."""

from pathlib import Path

from notebook_project.unredacted import MARKER, marked_directory, unredacted_inputs


def touch(path: Path, text: str = "x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_the_marker_name_is_generic():
    assert MARKER == ".unredacted"


def test_a_file_in_or_below_a_marked_directory_is_found(tmp_path):
    touch(tmp_path / "private" / MARKER, "do not publish")
    deep = touch(tmp_path / "private" / "a" / "b" / "records.csv")
    assert marked_directory(deep) == (tmp_path / "private").resolve()
    assert marked_directory(tmp_path / "private" / "a") == (tmp_path / "private").resolve()  # a directory too
    assert marked_directory(tmp_path / "private") == (tmp_path / "private").resolve()


def test_unmarked_directories_are_not_flagged(tmp_path):
    touch(tmp_path / "private" / MARKER)
    safe = touch(tmp_path / "redacted" / "records.csv")
    assert marked_directory(safe) is None


def test_the_nearest_marker_wins_and_an_ancestor_marker_covers_everything_below(tmp_path):
    touch(tmp_path / "outer" / MARKER)
    touch(tmp_path / "outer" / "inner" / MARKER)
    file = touch(tmp_path / "outer" / "inner" / "f.csv")
    assert marked_directory(file) == (tmp_path / "outer" / "inner").resolve()
    other = touch(tmp_path / "outer" / "other" / "g.csv")
    assert marked_directory(other) == (tmp_path / "outer").resolve()


def test_a_symlink_into_a_marked_directory_is_flagged(tmp_path):
    touch(tmp_path / "private" / MARKER)
    real = touch(tmp_path / "private" / "records.csv")
    safe = tmp_path / "data"
    safe.mkdir()
    (safe / "records.csv").symlink_to(real)
    (tmp_path / "alias").symlink_to(tmp_path / "private", target_is_directory=True)
    assert marked_directory(safe / "records.csv") == (tmp_path / "private").resolve()
    assert marked_directory(tmp_path / "alias" / "records.csv") == (tmp_path / "private").resolve()


def test_unredacted_inputs_lists_names_relative_to_the_data_root_sorted(tmp_path):
    data = tmp_path / "data"
    touch(tmp_path / "private" / MARKER)
    private_file = touch(tmp_path / "private" / "p.csv")
    clean_file = touch(data / "clean.csv")
    linked = data / "linked.csv"
    linked.symlink_to(private_file)
    names = unredacted_inputs([clean_file, linked, data / "sub" / "x.csv"
                               if (data / "sub").exists() else clean_file], relative_to=data)
    assert names == ["linked.csv"]
    assert unredacted_inputs([clean_file], relative_to=data) == []
    assert unredacted_inputs([], relative_to=data) == []
