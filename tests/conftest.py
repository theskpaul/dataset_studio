"""Test isolation: never read or write the developer's real Dataset Studio settings.

The app stores window state, the recent-directory list, shortcuts and the model
cache location through ``QSettings("DatasetStudio", "DatasetStudio")`` and a data
directory. Without this, running the suite pollutes the real application's
"Previous Directories" menu with pytest temp paths (and lets a developer's saved
shortcuts change test outcomes).
"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))          # tests/_source.py
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))   # the app package

_ISOLATED_HOME = tempfile.mkdtemp(prefix="dataset-studio-tests-")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("DATASET_STUDIO_NO_MOTION", "1")     # animations off in tests; test_motion.py turns them on
os.environ["DATASET_STUDIO_DATA_DIR"] = os.path.join(_ISOLATED_HOME, "data")


def pytest_configure(config):
    try:
        from PySide6.QtCore import QSettings
    except ImportError:  # PySide-less environments skip the Qt tests anyway
        return
    for fmt in (QSettings.NativeFormat, QSettings.IniFormat):
        for scope in (QSettings.UserScope, QSettings.SystemScope):
            QSettings.setPath(fmt, scope, os.path.join(_ISOLATED_HOME, "config"))
