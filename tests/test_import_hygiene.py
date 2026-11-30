"""Guards the explicit-import structure (no star imports, no dangling names)."""
import ast
import importlib
import os
import pkgutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _source_files():
    files = [ROOT / "main.py"]
    files += sorted(p for p in (ROOT / "app").rglob("*.py") if "__pycache__" not in p.parts)
    return files


def test_no_star_imports():
    offenders = []
    for path in _source_files():
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not offenders, "star imports are not allowed: " + ", ".join(offenders)


def test_no_undefined_names():
    pyflakes_checker = pytest.importorskip("pyflakes.checker")
    messages = pytest.importorskip("pyflakes.messages")
    problems = []
    for path in _source_files():
        tree = ast.parse(path.read_text())
        for msg in pyflakes_checker.Checker(tree, str(path)).messages:
            if isinstance(msg, messages.UndefinedName):
                problems.append(f"{path.relative_to(ROOT)}:{msg.lineno} {msg.message_args[0]}")
    assert not problems, "undefined names: " + ", ".join(problems)


def test_every_app_module_imports_and_internal_imports_resolve():
    import app

    modules = {}
    for info in pkgutil.walk_packages(app.__path__, "app."):
        modules[info.name] = importlib.import_module(info.name)
    missing = []
    for name, module in modules.items():
        tree = ast.parse(Path(module.__file__).read_text())
        package = module.__package__
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.level:
                target = importlib.util.resolve_name("." * node.level + (node.module or ""), package)
            else:
                target = node.module
            if not target or not target.startswith("app"):
                continue
            target_module = importlib.import_module(target)
            for alias in node.names:
                if not hasattr(target_module, alias.name):
                    try:
                        importlib.import_module(f"{target}.{alias.name}")
                    except ImportError:
                        missing.append(f"{name}: {target}.{alias.name}")
    assert not missing, "unresolvable internal imports: " + ", ".join(missing)
