from __future__ import annotations

import os
import zipfile
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, Signal

from .. import rejected_dirs as rd


class ZipExportSignals(QObject):
    finished = Signal(str)
    failed = Signal(str)


class DatasetZipExportTask(QRunnable):
    """Write and validate a dataset archive without blocking the GUI thread."""

    def __init__(self, directory, output, rejected_names=(), csv_text=None, rejected_dirs=(), everything=False):
        super().__init__()
        self.directory = Path(directory)
        self.output = Path(output)
        self.rejected_names = set(rejected_names)
        self.csv_text = csv_text
        self.rejected_dirs = rd.clean(rejected_dirs)
        self.everything = bool(everything)    # a complete project backup: hidden folders (marks, ratings) and rejected items included
        self.skipped_dirs = 0          # whole folders left out (counted at the top of each skipped tree)
        self.skipped_files = 0         # files left out because their image is rejected
        self.signals = ZipExportSignals()

    def run(self):
        temp_output = self.output.with_name(f".{self.output.name}.{os.getpid()}.tmp")
        try:
            with zipfile.ZipFile(temp_output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for root, dirnames, filenames in os.walk(self.directory, topdown=True, followlinks=False):
                    kept = []
                    for name in sorted(dirnames):
                        if name.startswith(".") and not self.everything:
                            continue
                        rel_dir = (Path(root) / name).relative_to(self.directory).as_posix()
                        if not self.everything and rd.covered(self.rejected_dirs, rel_dir):
                            self.skipped_dirs += 1                       # the whole sub-tree is left out
                            continue
                        kept.append(name)
                    dirnames[:] = kept
                    nested_rejected = set() if self.everything else (rd.rejected_names_in(root) if Path(root) != self.directory else self.rejected_names)
                    for name in sorted(filenames):
                        source = Path(root) / name
                        if source.is_symlink() or source.resolve() in {self.output, temp_output}:
                            continue
                        relative = source.relative_to(self.directory)
                        if name in nested_rejected:                      # a rejected image (and its caption), in any folder
                            self.skipped_files += 1
                            continue
                        archive.write(source, relative.as_posix())
                if self.csv_text is not None:
                    archive.writestr("captions.csv", self.csv_text)
            with zipfile.ZipFile(temp_output, "r") as archive:
                bad_member = archive.testzip()
                if bad_member is not None:
                    raise zipfile.BadZipFile(f"Corrupt ZIP member: {bad_member}")
            os.replace(temp_output, self.output)
            self.signals.finished.emit(str(self.output))
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            try:
                temp_output.unlink(missing_ok=True)
            except OSError:
                pass
            self.signals.failed.emit(str(exc))
