from __future__ import annotations

import contextlib
import json
import os
import sys

from PySide6.QtCore import QObject, Signal

from ..core import SD15_TOKENIZER_ROOT
from ..download_progress import DownloadCancelled, DownloadProgress, progress_bar_class


@contextlib.contextmanager
def _without_torch():
    """Import ``transformers`` for its tokenizer only, without pulling PyTorch into this process.

    ``transformers`` imports torch (hundreds of MB of memory, several seconds of CPU) whenever it is
    installed, but a tokenizer never needs it. ``USE_TORCH=0`` tells transformers not to. The variables
    are put back as soon as the import is done, so the AI worker processes started later see the normal
    environment. If torch is already imported nothing is changed. If this import fails the caller
    retries normally (see ``load_clip_tokenizer``).
    """
    names = ("USE_TORCH", "USE_TF", "USE_FLAX")
    if "torch" in sys.modules:
        yield
        return
    saved = {name: os.environ.get(name) for name in names}
    os.environ.update({"USE_TORCH": "0", "USE_TF": "0", "USE_FLAX": "0"})
    try:
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


_CLIP_SPLIT = r"""'s|'t|'re|'ve|'m|'ll|'d|[\p{L}]+|[\p{N}]|[^\s\p{L}\p{N}]+"""
_CLIP_MERGE_COUNT = 49152 - 256 - 2          # CLIP keeps only this many merge rules (same as transformers)


class ClipBpeTokenizer:
    """The CLIP text tokenizer built on the small ``tokenizers`` library only.

    It does the same steps as ``transformers.CLIPTokenizer`` (NFC, one space for any run of white
    space, lower case, the CLIP split rule, byte-level BPE with ``</w>`` word ends), but it never
    imports ``transformers``, so PyTorch is never pulled into the GUI process.
    ``count_content_tokens`` is what the caption box needs: the token count without the start and
    end tokens (the same number as ``len(input_ids) - 2`` from the old tokenizer).
    """

    def __init__(self, vocab_path, merges_path):
        from tokenizers import Regex, Tokenizer, decoders, models, normalizers, pre_tokenizers

        with open(vocab_path, "r", encoding="utf-8") as handle:
            vocab = json.load(handle)
        with open(merges_path, "r", encoding="utf-8") as handle:
            lines = handle.read().strip().split("\n")[1:_CLIP_MERGE_COUNT + 1]
        merges = [tuple(line.split()) for line in lines if line.strip()]
        tokenizer = Tokenizer(models.BPE(vocab=vocab, merges=merges, dropout=None, continuing_subword_prefix="",
                                         end_of_word_suffix="</w>", fuse_unk=False, unk_token="<|endoftext|>"))
        tokenizer.normalizer = normalizers.Sequence([normalizers.NFC(), normalizers.Replace(Regex(r"\s+"), " "),
                                                     normalizers.Lowercase()])
        tokenizer.pre_tokenizer = pre_tokenizers.Sequence([
            pre_tokenizers.Split(Regex(_CLIP_SPLIT), behavior="removed", invert=True),
            pre_tokenizers.ByteLevel(add_prefix_space=False)])
        tokenizer.decoder = decoders.ByteLevel()
        self._tokenizer = tokenizer

    def count_content_tokens(self, text: str) -> int:
        return len(self._tokenizer.encode(text, add_special_tokens=False).ids)

    def __call__(self, text, add_special_tokens=True, **_ignored):
        """Same shape as the old tokenizer call, so older code that calls it still works."""
        ids = self._tokenizer.encode(text, add_special_tokens=False).ids
        if add_special_tokens:
            ids = [49406] + ids + [49407]
        return {"input_ids": ids}


def _tokenizer_files():
    return [SD15_TOKENIZER_ROOT / name for name in ("vocab.json", "merges.txt", "tokenizer_config.json")]


# Set by ``TokenizerLoadWorker.run`` while it loads (and cleared afterwards): ``report(text, fraction)`` for the download.
# A module variable, not a parameter, so ``load_clip_tokenizer()`` keeps its signature.
_report = None
# Set by ``TokenizerLoadWorker.run`` too: returns True once the user asked to stop (the download then aborts).
_should_stop = None


def _ensure_tokenizer_files():
    from huggingface_hub import snapshot_download

    SD15_TOKENIZER_ROOT.mkdir(parents=True, exist_ok=True)
    if not all(path.is_file() for path in _tokenizer_files()):
        kwargs = {}
        report = _report
        if report is not None:
            report("Downloading the token counter files…", -1.0)
            kwargs["tqdm_class"] = progress_bar_class(DownloadProgress(report, "the token counter files", should_stop=_should_stop))
        snapshot_download(
            "openai/clip-vit-large-patch14",
            local_dir=str(SD15_TOKENIZER_ROOT),
            allow_patterns=["vocab.json", "merges.txt", "tokenizer_config.json",
                            "special_tokens_map.json", "config.json"],
            **kwargs,
        )


def _tokenizer_class():
    """``transformers.CLIPTokenizer``, imported without torch; imported the normal way if that fails."""
    try:
        with _without_torch():
            from transformers import CLIPTokenizer
    except Exception:
        from transformers import CLIPTokenizer
    return CLIPTokenizer


def load_clip_tokenizer(use_transformers: bool | None = None):
    """Load (and, if needed, download) the SD1.5 CLIP tokenizer. Returns it, or ``None`` on failure.

    The default is the light ``tokenizers``-only tokenizer (no PyTorch in this process). If that
    cannot be built, the old ``transformers`` tokenizer is tried. Set ``use_transformers=True`` (or the
    environment variable ``DATASET_STUDIO_TOKENIZER=transformers``) to go straight to the old one.
    This runs off the GUI thread. The caller owns the result; nothing is cached here.
    """
    if use_transformers is None:
        use_transformers = os.environ.get("DATASET_STUDIO_TOKENIZER", "").strip().lower() == "transformers"
    try:
        _ensure_tokenizer_files()
    except DownloadCancelled:
        raise                                  # the worker turns this into "stopped", not "failed"
    except (ImportError, OSError, RuntimeError, ValueError):
        return None
    if not use_transformers:
        try:
            return ClipBpeTokenizer(SD15_TOKENIZER_ROOT / "vocab.json", SD15_TOKENIZER_ROOT / "merges.txt")
        except Exception:
            pass
    try:
        CLIPTokenizer = _tokenizer_class()
        return CLIPTokenizer.from_pretrained(str(SD15_TOKENIZER_ROOT), local_files_only=True)
    except (ImportError, OSError, RuntimeError, ValueError):
        return None


class TokenizerLoadWorker(QObject):
    """Runs :func:`load_clip_tokenizer` in a QThread and reports back to the GUI thread."""
    # ``object`` payload: the tokenizer, or None when it could not be loaded.
    finished = Signal(object)
    phase = Signal(str, float)           # (text, fraction) while the tokenizer files are downloaded; fraction < 0 = unknown

    def __init__(self):
        super().__init__()
        self.cancel_requested = False

    def request_cancel(self):
        """Stop the download (2.15.0). The partly downloaded files are kept, so the next try resumes."""
        self.cancel_requested = True

    def run(self):
        global _report, _should_stop
        _report = lambda text, fraction: self.phase.emit(str(text), float(fraction))   # noqa: E731
        _should_stop = lambda: self.cancel_requested                                   # noqa: E731
        try:
            tokenizer = None if self.cancel_requested else load_clip_tokenizer()
        except DownloadCancelled:
            tokenizer = None
        finally:
            _report = None
            _should_stop = None
        self.finished.emit(tokenizer)
