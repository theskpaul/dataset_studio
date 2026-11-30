"""2.13.29: getting an upscaler model - safe download, checks, and the dialog (local test server, no internet)."""
import hashlib
import http.server
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
from app import upscaler_models as um  # noqa: E402
from test_scale_ratio_and_upscale import _pump, win  # noqa: E402,F401

np = pytest.importorskip("numpy")


def _tiny_model(path):
    """A real, valid x2 'upscaler' ONNX file (nearest-neighbour Resize), built without extra packages."""
    onnx = pytest.importorskip("onnx")
    from onnx import TensorProto, helper
    scales = helper.make_tensor("scales", TensorProto.FLOAT, [4], [1.0, 1.0, 2.0, 2.0])
    node = helper.make_node("Resize", ["x", "", "scales"], ["y"], mode="nearest")
    graph = helper.make_graph([node], "up2", [helper.make_tensor_value_info("x", TensorProto.FLOAT, [1, 3, "h", "w"])],
                              [helper.make_tensor_value_info("y", TensorProto.FLOAT, [1, 3, "H", "W"])], initializer=[scales])
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 13)])
    model.ir_version = 8
    onnx.save(model, str(path))


@pytest.fixture()
def server(tmp_path):
    served = tmp_path / "served"
    served.mkdir()

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(served), **k)

        def log_message(self, *args):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield served, f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def test_suggested_models_are_well_formed():
    assert um.SUGGESTED_MODELS and all(m.url.startswith("https://") and m.filename.endswith(".onnx") for m in um.SUGGESTED_MODELS)
    assert um.safe_filename("a b/../c?x=1") == "c.onnx" and um.safe_filename("") == "upscaler.onnx"
    assert um.safe_filename("https://h/x/Model v2.ONNX?dl=1") == "Model_v2.ONNX"


def test_download_validates_hash_scheme_size_and_never_keeps_partials(tmp_path, server):
    served, base = server
    (served / "up.onnx").write_bytes(b"not a model at all")
    out = tmp_path / "models"
    with pytest.raises(ValueError, match="https"):
        um.download_model(base + "/up.onnx", out)                                       # plain http refused by default
    with pytest.raises(RuntimeError, match="not a usable upscaler"):
        um.download_model(base + "/up.onnx", out, allow_http=True)                      # downloads, then fails the load check
    assert list(out.iterdir()) == []                                                    # nothing partial or invalid left behind
    with pytest.raises(ValueError, match="SHA-256"):
        um.download_model(base + "/up.onnx", out, allow_http=True, expected_sha256="0" * 64)
    with pytest.raises(ValueError, match="64 hex"):
        um.download_model(base + "/up.onnx", out, allow_http=True, expected_sha256="abc")
    with pytest.raises(ValueError, match="limit"):
        um.download_model(base + "/up.onnx", out, allow_http=True, max_bytes=5)
    assert list(out.iterdir()) == []


def test_good_model_downloads_with_progress_checks_hash_and_is_not_overwritten(tmp_path, server):
    served, base = server
    _tiny_model(served / "good.onnx")
    digest = hashlib.sha256((served / "good.onnx").read_bytes()).hexdigest()
    out, seen = tmp_path / "models", []
    result = um.download_model(base + "/good.onnx", out, expected_sha256=digest.upper(), allow_http=True, progress=lambda d, t: seen.append((d, t)))
    assert result.path == out / "good.onnx" and result.scale == 2 and result.sha256 == digest
    assert seen and seen[-1][0] == result.size
    again = um.download_model(base + "/good.onnx", out, allow_http=True)
    assert again.path == result.path                                                     # same content: reused
    (out / "other.onnx").write_bytes(b"different content")
    _tiny_model(served / "other.onnx")
    third = um.download_model(base + "/other.onnx", out, allow_http=True)
    assert third.path.name == "other_2.onnx" and (out / "other.onnx").read_bytes() == b"different content"


def test_cancel_removes_the_partial_file(tmp_path, server):
    served, base = server
    _tiny_model(served / "good.onnx")
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(um.DownloadCancelled):
        um.download_model(base + "/good.onnx", tmp_path / "m", allow_http=True, cancel=cancel)
    assert list((tmp_path / "m").iterdir()) == []


def test_use_a_local_file_copies_it_after_checking(tmp_path):
    src = tmp_path / "mine.onnx"
    _tiny_model(src)
    result = um.install_local_model(src, tmp_path / "models")
    assert result.path.read_bytes() == src.read_bytes() and result.scale == 2
    bad = tmp_path / "bad.onnx"
    bad.write_bytes(b"junk")
    with pytest.raises(RuntimeError):
        um.install_local_model(bad, tmp_path / "models")
    assert [p.name for p in (tmp_path / "models").iterdir()] == ["mine.onnx"]


def test_dialog_downloads_in_a_thread_and_sets_the_model(win, tmp_path, server, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    served, base = server
    _tiny_model(served / "good.onnx")
    monkeypatch.setattr(um, "UPSCALER_DIR", tmp_path / "models")
    monkeypatch.setattr(um.download_model, "__defaults__", (tmp_path / "models",) + um.download_model.__defaults__[1:])
    from app.dialogs import UpscalerModelDialog
    from app.workers import ModelDownloadWorker
    chosen = []
    monkeypatch.setattr(type(win), "_set_upscale_model_path", lambda self, path: chosen.append(path))
    dialog = UpscalerModelDialog(win)
    dialog._start(ModelDownloadWorker(url=base + "/good.onnx", allow_http=True), "go")
    for _ in range(200):
        _pump(20)
        if chosen:
            break
    assert chosen and Path(chosen[0]).name == "good.onnx" and "×2 upscaler" in dialog.status.text()
    assert dialog.download_button.isEnabled() and dialog._thread is None
    dialog.reject()
