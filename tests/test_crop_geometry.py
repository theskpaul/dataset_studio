from pathlib import Path

from PIL import Image

from app.face_crop_process import MODEL_NAME, MODEL_DIR_NAME, PROTO_NAME


from app.crop_utils import fit_crop_to_ratio, resize_crop_with_ratio


def test_face_crop_ratio_and_bounds():
    rect = fit_crop_to_ratio((400, 200, 200, 260), (1000, 1200), 1.0, 0.15)
    x1, y1, x2, y2 = rect
    assert 0 <= x1 < x2 <= 1000
    assert 0 <= y1 < y2 <= 1200
    assert abs((x2 - x1) / (y2 - y1) - 1.0) < 0.02


def test_face_crop_never_exceeds_image():
    rect = fit_crop_to_ratio((0, 0, 900, 1100), (1000, 1200), 2 / 3, 0.25)
    x1, y1, x2, y2 = rect
    assert 0 <= x1 < x2 <= 1000
    assert 0 <= y1 < y2 <= 1200


def test_crop_output_can_be_written(tmp_path: Path):
    source = tmp_path / "source.png"
    target = tmp_path / "out.png"
    Image.new("RGB", (100, 80), "white").save(source)
    with Image.open(source) as image:
        image.crop((10, 10, 60, 60)).save(target)
    assert target.is_file()
    with Image.open(target) as image:
        assert image.size == (50, 50)


def test_face_detector_model_names_are_stable():
    assert MODEL_DIR_NAME == "face-detector"
    assert PROTO_NAME.endswith(".prototxt")
    assert MODEL_NAME.endswith(".caffemodel")


def test_interactive_crop_has_configurable_minimum_size():
    rect = resize_crop_with_ratio((400, 300, 400, 400), (405, 305), "br", (1200, 900), 1.0, 256, 256)
    assert rect[2] >= 256
    assert rect[3] >= 256


def test_interactive_freeform_crop_has_independent_minimums():
    rect = resize_crop_with_ratio((400, 300, 400, 400), (405, 305), "br", (1200, 900), None, 300, 180)
    assert rect[2] >= 300
    assert rect[3] >= 180


def test_face_crop_respects_minimum_size_and_ratio():
    rect = fit_crop_to_ratio((480, 480, 40, 40), (1000, 1000), 1.0, 0.0, 256, 256)
    assert rect[2] - rect[0] >= 256
    assert rect[3] - rect[1] >= 256
    assert abs((rect[2] - rect[0]) / (rect[3] - rect[1]) - 1.0) < 0.02


def test_face_crop_respects_rectangular_minimums():
    rect = fit_crop_to_ratio((480, 480, 40, 40), (1000, 1000), 9 / 16, 0.0, 256, 456)
    width = rect[2] - rect[0]
    height = rect[3] - rect[1]
    assert width >= 256
    assert height >= 456
    assert abs(width / height - 9 / 16) < 0.02


def test_interactive_square_crop_stays_square_at_right_boundary():
    rect = resize_crop_with_ratio((400, 250, 300, 300), (1200, 600), "br", (1200, 900), 1.0, 64)
    assert abs(rect[2] / rect[3] - 1.0) < 0.03
    assert rect[0] + rect[2] <= 1200
    assert rect[1] + rect[3] <= 900


def test_interactive_landscape_crop_stays_ratio_at_bottom_boundary():
    rect = resize_crop_with_ratio((300, 200, 500, 281), (900, 900), "br", (1000, 900), 16 / 9, 64)
    assert abs(rect[2] / rect[3] - 16 / 9) < 0.03
    assert rect[0] + rect[2] <= 1000
    assert rect[1] + rect[3] <= 900


def test_interactive_portrait_crop_stays_ratio_at_right_boundary():
    rect = resize_crop_with_ratio((500, 150, 200, 356), (1000, 500), "br", (1000, 700), 9 / 16, 64)
    assert abs(rect[2] / rect[3] - 9 / 16) < 0.03
    assert rect[0] + rect[2] <= 1000
    assert rect[1] + rect[3] <= 700

from app.scale_utils import target_size


def test_scale_target_exact_dimensions_supports_up_and_down():
    assert target_size(512, 512, 768, 768) == (768, 768)
    assert target_size(1024, 1024, 768, 768) == (768, 768)


def test_scale_target_preserves_aspect_when_requested():
    assert target_size(1024, 512, 768, 768, True) == (768, 384)
    assert target_size(512, 1024, 768, 768, True) == (384, 768)


def test_scale_target_never_returns_zero():
    assert target_size(1, 1, 1, 1) == (1, 1)
