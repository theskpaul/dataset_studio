from pathlib import Path

from _source import read_source

ROOT = Path(__file__).parents[1]

def test_supported_resampling_methods():
    src = read_source("app/windows/mixins/settings.py")
    for name in ["Nearest Neighbor", "Box", "Bilinear", "Hamming", "Bicubic", "Lanczos"]:
        assert name in src

def test_recommended_scaling_defaults():
    src = read_source("app/main_window.py")
    assert '"scale/up_method", "BICUBIC"' in src
    assert '"scale/down_method", "LANCZOS"' in src

def test_scaling_uses_direction_specific_method():
    src = read_source("app/windows/mixins/file_ops.py")
    assert "self.scale_up_method if" in src
    assert "self.scale_down_method" in src

def test_session_restore_setting():
    src = read_source("app/main_window.py")
    assert '"session/restore_last", True' in src
    assert "_restore_last_session" in src

def test_pillow_resampling_members_exist():
    from PIL import Image
    for name in ("NEAREST", "BOX", "BILINEAR", "HAMMING", "BICUBIC", "LANCZOS"):
        assert hasattr(Image.Resampling, name)

def test_direction_specific_filters_produce_requested_size():
    from PIL import Image
    image = Image.new("RGB", (512, 512))
    up = image.resize((768, 768), Image.Resampling.BICUBIC)
    down = Image.new("RGB", (1024, 1024)).resize((768, 768), Image.Resampling.LANCZOS)
    assert up.size == (768, 768)
    assert down.size == (768, 768)

def test_settings_page_uses_native_group_boxes():
    src = read_source("app/main_window.py")
    assert 'QGroupBox("Image Scaling")' in src
    assert 'QGroupBox("Session")' in src
    assert 'QGroupBox("Appearance")' in src

def test_session_state_is_persisted_on_close():
    src = read_source("app/windows/mixins/ai.py")
    assert "self._save_last_session()" in src
