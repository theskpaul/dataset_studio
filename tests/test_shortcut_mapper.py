
from _source import read_source


def test_shortcut_mapper_is_connected_to_global_actions():
    source = read_source("app/windows/mixins/appearance.py")
    mapper = read_source("app/shortcut_mapper.py")
    assert "def global_actions(self, menu_bar=None):" in source
    assert "ShortcutMapperDialog" in source
    assert "Shortcut already used" in mapper
    assert "shortcuts/" in mapper
