from app.crop_utils import apply_size_constraint, resize_crop_with_ratio


def test_minimum_size_grows_around_existing_crop_center():
    grown = apply_size_constraint((100, 100, 50, 50), 200, 200, (800, 600), mode="minimum")
    assert grown == (25, 25, 200, 200)


def test_fixed_size_resizes_in_place_and_no_limit_is_unchanged():
    assert apply_size_constraint((100, 120, 300, 200), 80, 60, (800, 600), mode="fixed") == (210, 190, 80, 60)
    rect = (100, 120, 300, 200)
    assert apply_size_constraint(rect, 80, 60, (800, 600), mode="none") == rect


def test_move_uses_pointer_delta_from_drag_start():
    moved = resize_crop_with_ratio(
        (100, 100, 50, 50), (160, 140), "move", (800, 600), None,
        drag_start=(110, 110),
    )
    assert moved == (150, 130, 50, 50)
