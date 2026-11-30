
from app.core import natural_sort_key, find_pairs


def test_numeric_filename_order_is_natural():
    names = ["10.png", "100.png", "2.png", "99.png"]
    assert sorted(names, key=natural_sort_key) == ["2.png", "10.png", "99.png", "100.png"]


def test_find_pairs_uses_natural_filename_order(tmp_path):
    for name in ("10.png", "100.png", "2.png", "99.png"):
        (tmp_path / name).write_bytes(b"x")
    assert [pair.image_path.name for pair in find_pairs(tmp_path)] == [
        "2.png", "10.png", "99.png", "100.png"
    ]


def test_snapshot_contains_image_and_caption_change_signatures(tmp_path):
    image = tmp_path / "1.png"
    image.write_bytes(b"a")
    caption = tmp_path / "1.txt"
    caption.write_text("old")
    from app.windows.mixins.workspace import WorkspaceMixin

    first = WorkspaceMixin._make_directory_snapshot(tmp_path)
    image.write_bytes(b"updated")
    caption.write_text("new")
    second = WorkspaceMixin._make_directory_snapshot(tmp_path)
    assert first != second
