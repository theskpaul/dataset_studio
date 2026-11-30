
from _source import read_source


def test_motion_policy_has_reduced_effects_and_bounded_duration():
    motion = read_source("app/motion.py")
    window = read_source("app/main_window.py")
    assert "useHoverEffects" in motion
    assert "min(600" in motion
    assert "settings_motion_duration" in window
