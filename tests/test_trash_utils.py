
from app.trash_utils import restore_from_trash, trash_path


def test_trash_path_round_trip_restores_exact_directory(monkeypatch, tmp_path):
    xdg = tmp_path / "xdg"
    source_parent = tmp_path / "dataset"
    source_parent.mkdir()
    target = source_parent / "group"
    target.mkdir()
    (target / "image.png").write_bytes(b"image")
    nested = target / "nested"
    nested.mkdir()
    (nested / "caption.txt").write_text("caption", encoding="utf-8")
    monkeypatch.setenv("XDG_DATA_HOME", str(xdg))

    entry = trash_path(target)
    assert not target.exists()
    assert entry.trashed_path.exists()
    assert entry.info_path.exists()
    assert "[Trash Info]" in entry.info_path.read_text(encoding="utf-8")
    assert "Path=" in entry.info_path.read_text(encoding="utf-8")

    restore_from_trash(entry)
    assert target.is_dir()
    assert (target / "image.png").read_bytes() == b"image"
    assert (target / "nested" / "caption.txt").read_text(encoding="utf-8") == "caption"
    assert not entry.info_path.exists()
