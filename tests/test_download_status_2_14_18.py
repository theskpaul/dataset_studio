"""2.14.18: every download (WD14, Florence-2, CLIP, tokenizer, face detector) reports what it is doing, with progress."""
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QLabel, QPushButton  # noqa: E402

from app import download_progress, face_crop_process, notifications  # noqa: E402
from app.workers import ai_worker as ai_module  # noqa: E402
from app.workers import tokenizer_loader as tokenizer_module  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class FakePipe:
    """The parent end of a worker pipe: hands out prepared messages, then reports a finished process."""

    def __init__(self, messages):
        self.messages = list(messages)

    def poll(self, _timeout=0):
        return bool(self.messages)

    def recv(self):
        return self.messages.pop(0)

    def close(self):
        pass


class FakeProcess:
    exitcode = 0

    def is_alive(self):
        return False

    def join(self, timeout=None):
        pass

    def terminate(self):
        pass

    def kill(self):
        pass


# ---- the shared helper ------------------------------------------------------------------------------------------
def test_format_progress_known_and_unknown_size():
    text, fraction = download_progress.format_progress("Florence-2 model", 512 * 1024 ** 2, 2 * 1024 ** 3)
    assert fraction == 0.25 and text == "Downloading Florence-2 model 25% (512 MB of 2.00 GB)"
    assert download_progress.format_progress("x", 5, 0) == ("Downloading x…", -1.0)


def test_download_progress_uses_its_label():
    seen = []
    progress = download_progress.DownloadProgress(lambda t, f: seen.append((t, f)), "similarity model (CLIP)")
    progress.update(1, 0, 3, "it")
    assert seen[-1] == ("Downloading similarity model (CLIP)…", -1.0)
    progress.update(2, 100, 400, "B")
    assert seen[-1][1] == 0.25 and seen[-1][0].startswith("Downloading similarity model (CLIP) 25%")


def test_throttle_limits_ticks_but_not_phase_messages(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(download_progress.time, "monotonic", lambda: now[0])
    sent = []
    report = download_progress.throttled(lambda t, f: sent.append((t, f)), interval=0.25)
    report("Downloading a 1%", 0.01)
    now[0] += 0.05
    report("Downloading a 2%", 0.02)                       # too soon: dropped
    now[0] += 0.05
    report("Loading the model…", -1.0)                     # phase messages always go through
    now[0] += 0.05
    report("Downloading a 100%", 1.0)                      # the last tick always goes through
    now[0] += 0.30
    report("Downloading a 50%", 0.5)
    assert [t for t, _ in sent] == ["Downloading a 1%", "Loading the model…", "Downloading a 100%", "Downloading a 50%"]


def test_throttle_survives_a_broken_pipe():
    def broken(_t, _f):
        raise BrokenPipeError()
    download_progress.throttled(broken)("Loading…", -1.0)         # must not raise


def test_hf_progress_class_feeds_the_report():
    pytest.importorskip("huggingface_hub")
    seen = []
    progress = download_progress.DownloadProgress(lambda t, f: seen.append((t, f)), "model")
    bar = download_progress.progress_bar_class(progress)(total=1000, unit="B", unit_scale=True, disable=False, file=open("/dev/null", "w"))
    bar.update(250)
    bar.close()
    assert seen[-1][1] == 0.25


# ---- AIWorker: the hook and the download helper ----------------------------------------------------------------------
def test_say_does_nothing_without_a_hook_and_never_raises():
    ai_module.AIWorker.status_report = None
    ai_module._say("x")                                    # no hook: silent
    ai_module.AIWorker.status_report = lambda t, f: 1 / 0
    try:
        ai_module._say("x")                                # a broken hook must not stop the work
    finally:
        ai_module.AIWorker.status_report = None


def test_download_helper_passes_label_and_progress_class(tmp_path, monkeypatch):
    hub = pytest.importorskip("huggingface_hub")
    seen, calls = [], []

    def fake_snapshot(model_id, **kwargs):
        calls.append((model_id, kwargs))
        bar = kwargs["tqdm_class"](total=1000, unit="B", unit_scale=True, disable=False, file=open("/dev/null", "w"))
        bar.update(500)
        bar.close()

    monkeypatch.setattr(hub, "snapshot_download", fake_snapshot)
    ai_module.AIWorker.status_report = lambda t, f: seen.append((t, f))
    try:
        ai_module._download_snapshot(tmp_path / "m", "org/model", "Florence-2 model", allow_patterns=["*.json"])
    finally:
        ai_module.AIWorker.status_report = None
    assert calls[0][0] == "org/model" and calls[0][1]["allow_patterns"] == ["*.json"] and calls[0][1]["local_dir"] == str(tmp_path / "m")
    assert seen[0] == ("Downloading Florence-2 model…", -1.0)
    assert seen[-1][1] == 0.5 and seen[-1][0].startswith("Downloading Florence-2 model 50%")


def test_download_helper_without_a_hook_adds_no_progress_class(tmp_path, monkeypatch):
    hub = pytest.importorskip("huggingface_hub")
    calls = []
    monkeypatch.setattr(hub, "snapshot_download", lambda model_id, **kw: calls.append(kw))
    ai_module.AIWorker.status_report = None
    ai_module._download_snapshot(tmp_path / "m", "org/model", "x")
    assert "tqdm_class" not in calls[0]


def test_every_model_load_in_the_ai_worker_says_what_it_does():
    text = (ROOT / "app/workers/ai_worker.py").read_text(encoding="utf-8")
    assert text.count("_download_snapshot(") >= 5                    # helper + Florence, CLIP and both WD14 paths
    assert text.count("_guarded_download(model_dir, snapshot_download") == 1        # only inside the helper
    for phrase in ("Florence-2 model", "similarity model (CLIP)", "WD14 model", "Loading the Florence-2 model", "Loading the similarity model",
                   "Loading the WD14 model"):
        assert phrase in text, phrase


# ---- the subprocess entry points set the hook --------------------------------------------------------------------------
class _FakeAIWorker:
    status_report = None

    def __init__(self, *args):
        self.model_name = args[1] if len(args) > 1 else ""
        self.trigger = ""

    def _generate_wd14(self):
        _FakeAIWorker.status_report("Downloading WD14 model 10% (1 MB of 10 MB)", 0.1)
        _FakeAIWorker.status_report("Loading the WD14 model…", -1.0)
        return "a, b"

    def generate_embedding(self):
        _FakeAIWorker.status_report("Loading the similarity model…", -1.0)
        return [0.1, 0.2]


class _Sink:
    def __init__(self):
        self.sent = []

    def send(self, message):
        self.sent.append(message)

    def close(self):
        self.sent.append("closed")


def test_single_caption_process_sends_status_before_the_result(monkeypatch):
    import app.workers as workers
    from app import ai_caption_process
    monkeypatch.setattr(workers, "AIWorker", _FakeAIWorker)
    sink = _Sink()
    ai_caption_process.run_ai_caption_process(sink, "a.png", "org/wd14", "", "", 0.35, 0.85)
    kinds = [m[0] for m in sink.sent if isinstance(m, tuple)]
    assert kinds == ["status", "status", "result"]
    assert sink.sent[0][1].startswith("Downloading WD14 model") and sink.sent[2] == ("result", "a, b")


def test_batch_caption_process_sends_five_part_status(monkeypatch):
    import app.workers as workers
    from app import ai_caption_process
    monkeypatch.setattr(workers, "AIWorker", _FakeAIWorker)
    sink = _Sink()
    ai_caption_process.run_ai_caption_batch_process(sink, ["a.png"], "org/wd14", "", "", 0.35, 0.85)
    assert sink.sent[0][:2] == ("status", 0) and len(sink.sent[0]) == 5 and sink.sent[0][4] == 0.1
    assert [m[0] for m in sink.sent if isinstance(m, tuple)] == ["status", "status", "result", "finished"]


def test_embedding_process_sends_status(monkeypatch):
    import app.workers as workers
    from app import image_embedding_process
    monkeypatch.setattr(workers, "AIWorker", _FakeAIWorker)
    sink = _Sink()
    image_embedding_process.run_image_embedding_process(sink, ["a.png"])
    assert [m[0] for m in sink.sent if isinstance(m, tuple)] == ["status", "result", "finished"]


# ---- the parent workers forward the status ---------------------------------------------------------------------------------
def test_single_caption_worker_emits_phase_then_finishes(qapp, monkeypatch):
    from app import ai_caption_process
    pipe = FakePipe([("status", "Downloading WD14 model 10%", 0.1), ("status", "Loading the WD14 model…", -1.0), ("result", "a, b")])
    monkeypatch.setattr(ai_caption_process, "start_ai_caption_process", lambda *a, **k: (FakeProcess(), pipe))
    worker = ai_module.AIWorker("a.png", "org/wd14", "", "", 0.35, 0.85)
    phases, done, failed = [], [], []
    worker.phase.connect(lambda t, f: phases.append((t, f)))
    worker.finished.connect(done.append)
    worker.failed.connect(failed.append)
    worker.run()
    assert phases == [("Downloading WD14 model 10%", pytest.approx(0.1)), ("Loading the WD14 model…", -1.0)]
    assert done == ["a, b"] and failed == []


def test_single_caption_worker_still_reports_errors(qapp, monkeypatch):
    from app import ai_caption_process
    pipe = FakePipe([("status", "Downloading x…", -1.0), ("error", "RuntimeError: no network")])
    monkeypatch.setattr(ai_caption_process, "start_ai_caption_process", lambda *a, **k: (FakeProcess(), pipe))
    worker = ai_module.AIWorker("a.png", "org/wd14", "", "", 0.35, 0.85)
    failed = []
    worker.failed.connect(failed.append)
    worker.run()
    assert failed == ["RuntimeError: no network"]


def test_batch_worker_emits_phase_and_does_not_count_it(qapp, monkeypatch):
    from app import ai_caption_process
    from app.workers import BatchAICaptionWorker
    pipe = FakePipe([("status", 0, "Downloading Florence-2 model 40%", "", 0.4), ("status", 0, "Loading the Florence-2 model…", "", -1.0),
                     ("result", 1, "a.png", "a caption", ""), ("finished", 1, "", "", "")])
    monkeypatch.setattr(ai_caption_process, "start_ai_caption_batch_process", lambda *a, **k: (FakeProcess(), pipe))
    worker = BatchAICaptionWorker(["a.png"], "Florence-2", "Caption", "", 0.35, 0.85)
    phases, progress, reports = [], [], []
    worker.phase.connect(lambda t, f: phases.append((t, f)))
    worker.progress.connect(lambda *a: progress.append(a))
    worker.finished.connect(reports.append)
    worker.run()
    assert [t for t, _ in phases] == ["Downloading Florence-2 model 40%", "Loading the Florence-2 model…"]
    assert progress == [(1, 1, "a.png", "a caption")] and reports[0]["results"] == {"a.png": "a caption"}


def test_embedding_worker_emits_phase(qapp, monkeypatch):
    from app import image_embedding_process
    from app.workers import ImageEmbeddingWorker
    pipe = FakePipe([("status", 0, "Downloading similarity model (CLIP) 50%", None, 0.5), ("result", 1, "a.png", [0.1], ""), ("finished", 1, "", None, "")])
    monkeypatch.setattr(image_embedding_process, "start_image_embedding_process", lambda paths: (FakeProcess(), pipe))
    worker = ImageEmbeddingWorker(["a.png"])
    phases, reports = [], []
    worker.phase.connect(lambda t, f: phases.append((t, f)))
    worker.finished.connect(reports.append)
    worker.run()
    assert phases == [("Downloading similarity model (CLIP) 50%", 0.5)] and reports[0]["results"] == {"a.png": [0.1]}


# ---- the screens -----------------------------------------------------------------------------------------------------------
def test_batch_dialog_switches_between_download_bar_and_image_count(qapp):
    from app.dialogs.batch_progress import BatchProgressDialog
    dialog = BatchProgressDialog(7)
    dialog.set_phase("Downloading WD14 model 25% (1 MB of 4 MB)", 0.25)
    assert dialog.label.text().startswith("Downloading WD14 model 25%") and dialog.progress.maximum() == 1000 and dialog.progress.value() == 250
    dialog.set_phase("Loading the WD14 model…", -1.0)
    assert dialog.progress.maximum() == 0                                  # endless busy bar
    dialog.set_progress(1, 7, "a.png", "caption")
    assert dialog.progress.maximum() == 7 and dialog.progress.value() == 1 and "1/7" in dialog.label.text()


def test_single_caption_screen_shows_the_phase(qapp):
    from app.windows.mixins.ai import AIMixin
    center = notifications.NotificationCenter()
    task = center.start_task("AI caption", detail="a.png")
    overlay = types.SimpleNamespace(label=QLabel("Generating AI text…"), _position_label=lambda: None)
    owner = types.SimpleNamespace(processing_overlay=overlay, notifications=center, _ai_task=task)
    AIMixin._ai_phase(owner, "Downloading Florence-2 model 30% (1 MB of 3 MB)", 0.3)
    assert overlay.label.text().startswith("Downloading Florence-2 model 30%")
    assert task.fraction == 0.3 and "Downloading Florence-2 model" in task.summary()
    AIMixin._ai_phase(owner, "Loading the Florence-2 model…", -1.0)
    assert task.fraction is None and center.headline_progress() == -1


def test_batch_screen_shows_the_phase_and_returns_to_counts(qapp):
    from app.dialogs.batch_progress import BatchProgressDialog
    from app.windows.mixins.ai import AIMixin
    center = notifications.NotificationCenter()
    task = center.start_task("AI captions for untagged images", total=5)
    owner = types.SimpleNamespace(batch_ai_dialog=BatchProgressDialog(5), notifications=center, _batch_ai_task=task)
    AIMixin._batch_ai_phase(owner, "Downloading WD14 model 60%", 0.6)
    assert task.fraction == 0.6 and "5" not in task.summary().split("—")[0].replace("AI captions for untagged images", "")
    AIMixin._batch_ai_progress(owner, 1, 5, "a.png", "caption")
    assert task.fraction == 0.2 and "1/5" in task.summary()


def test_similarity_dialog_handles_the_phase():
    text = (ROOT / "app/dialogs/similarity_search.py").read_text(encoding="utf-8")
    assert "self._worker.phase.connect(self._on_phase)" in text and "def _on_phase" in text
    assert "setRange(0, total)" in text                                    # back to counting images


# ---- tokenizer ---------------------------------------------------------------------------------------------------------------
def test_tokenizer_worker_reports_download_and_clears_the_hook(qapp, monkeypatch):
    seen = []

    def fake_load():
        tokenizer_module._report("Downloading the token counter files 50%", 0.5)
        return object()

    monkeypatch.setattr(tokenizer_module, "load_clip_tokenizer", fake_load)
    worker = tokenizer_module.TokenizerLoadWorker()
    loaded = []
    worker.phase.connect(lambda t, f: seen.append((t, f)))
    worker.finished.connect(loaded.append)
    worker.run()
    assert seen == [("Downloading the token counter files 50%", 0.5)] and len(loaded) == 1
    assert tokenizer_module._report is None


def test_tokenizer_download_uses_the_report(tmp_path, monkeypatch):
    hub = pytest.importorskip("huggingface_hub")
    calls = []
    monkeypatch.setattr(hub, "snapshot_download", lambda model_id, **kw: calls.append(kw))
    monkeypatch.setattr(tokenizer_module, "SD15_TOKENIZER_ROOT", tmp_path / "tok")
    seen = []
    monkeypatch.setattr(tokenizer_module, "_report", lambda t, f: seen.append((t, f)))
    tokenizer_module._ensure_tokenizer_files()
    assert seen[0] == ("Downloading the token counter files…", -1.0) and "tqdm_class" in calls[0]


def test_tokenizer_task_shows_the_phase(qapp):
    from app.windows.mixins.file_ops.caption_tokens import CaptionTokensMixin
    center = notifications.NotificationCenter()
    task = center.start_task("Loading the token counter")
    owner = types.SimpleNamespace(notifications=center, _tokenizer_task=task)
    CaptionTokensMixin._tokenizer_phase(owner, "Downloading the token counter files 40%", 0.4)
    assert task.fraction == 0.4 and "Downloading the token counter files 40%" in center.headline()


# ---- face detector ------------------------------------------------------------------------------------------------------------
class _Response:
    def __init__(self, data, with_length=True):
        self.data, self.pos = data, 0
        self.headers = {"Content-Length": str(len(data))} if with_length else {}

    def read(self, size):
        chunk = self.data[self.pos:self.pos + size]
        self.pos += len(chunk)
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_face_detector_download_reports_progress(tmp_path, monkeypatch):
    data = b"x" * (600 * 1024)
    monkeypatch.setattr(face_crop_process.urllib.request, "urlopen", lambda *a, **k: _Response(data))
    seen = []
    face_crop_process._download("https://example.invalid/deploy.prototxt", tmp_path / "deploy.prototxt", lambda t, f: seen.append((t, f)))
    assert (tmp_path / "deploy.prototxt").read_bytes() == data
    assert seen[0][1] == 0.0 and seen[-1][1] == 1.0 and seen[-1][0].startswith("Downloading face detector 100%")
    assert [f for _, f in seen] == sorted(f for _, f in seen)


def test_face_detector_download_without_length_shows_busy(tmp_path, monkeypatch):
    monkeypatch.setattr(face_crop_process.urllib.request, "urlopen", lambda *a, **k: _Response(b"y" * 4096, with_length=False))
    seen = []
    face_crop_process._download("https://example.invalid/deploy.prototxt", tmp_path / "deploy.prototxt", lambda t, f: seen.append((t, f)))
    assert all(f == -1.0 for _, f in seen) and seen[0][0] == "Downloading face detector…"


def test_face_detection_worker_sends_status_then_result(monkeypatch):
    def fake_detect(paths, root, confidence, report=None):
        report("Downloading face detector 50% (1 MB of 2 MB)", 0.5)
        return {"a.png": []}

    monkeypatch.setattr(face_crop_process, "detect_faces", fake_detect)
    sink = _Sink()
    face_crop_process._worker(sink, ["a.png"], "/tmp", 0.5)
    assert sink.sent[0] == ("status", ("Downloading face detector 50% (1 MB of 2 MB)", 0.5)) and sink.sent[1] == ("result", {"a.png": []})


def test_crop_dialog_button_shows_the_download(qapp):
    from app.dialogs.crop_dialog import CropDialog
    owner = types.SimpleNamespace(detect_button=QPushButton("Detecting…"))
    CropDialog._show_detection_phase(owner, "Downloading face detector 40% (1 MB of 2 MB)", 0.4)
    assert owner.detect_button.text() == "Downloading… 40%"
    CropDialog._show_detection_phase(owner, "Loading the face detector…", -1.0)
    assert owner.detect_button.text() == "Loading the face detector…"
    text = (ROOT / "app/dialogs/crop_dialog.py").read_text(encoding="utf-8")
    assert 'if kind == "status"' in text


# ---- a failed model download stops the batch with one reason ----------------------------------------------------------------
class _NoNetworkWorker(_FakeAIWorker):
    calls = 0

    def _generate_wd14(self):
        _NoNetworkWorker.calls += 1
        type(self).status_report("Downloading WD14 model…", -1.0)
        raise RuntimeError("no network")

    def generate_embedding(self):
        _NoNetworkWorker.calls += 1
        raise RuntimeError("no network")


def test_batch_captions_stop_at_the_first_download_failure(monkeypatch):
    import app.workers as workers
    from app import ai_caption_process
    _NoNetworkWorker.calls = 0
    monkeypatch.setattr(workers, "AIWorker", _NoNetworkWorker)
    sink = _Sink()
    ai_caption_process.run_ai_caption_batch_process(sink, ["a.png", "b.png", "c.png"], "org/wd14", "", "", 0.35, 0.85)
    kinds = [m[0] for m in sink.sent if isinstance(m, tuple)]
    assert kinds == ["status", "fatal"] and "no network" in sink.sent[1][4] and _NoNetworkWorker.calls == 1


def test_batch_captions_keep_going_after_an_image_error_once_the_model_works(monkeypatch):
    import app.workers as workers
    from app import ai_caption_process

    class Flaky(_FakeAIWorker):
        count = 0

        def _generate_wd14(self):
            Flaky.count += 1
            if Flaky.count == 2:
                raise RuntimeError("broken image")
            return "ok"

    monkeypatch.setattr(workers, "AIWorker", Flaky)
    sink = _Sink()
    ai_caption_process.run_ai_caption_batch_process(sink, ["a.png", "b.png", "c.png"], "org/wd14", "", "", 0.35, 0.85)
    assert [m[0] for m in sink.sent if isinstance(m, tuple)] == ["result", "error", "result", "finished"]


def test_embeddings_stop_at_the_first_download_failure(monkeypatch):
    import app.workers as workers
    from app import image_embedding_process
    _NoNetworkWorker.calls = 0
    monkeypatch.setattr(workers, "AIWorker", _NoNetworkWorker)
    sink = _Sink()
    image_embedding_process.run_image_embedding_process(sink, ["a.png", "b.png"])
    assert [m[0] for m in sink.sent if isinstance(m, tuple)] == ["fatal"] and _NoNetworkWorker.calls == 1
