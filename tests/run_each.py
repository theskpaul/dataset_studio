"""Run every test file in its own process (the full suite stops partway when run as one process
in a sandbox). Usage: ``QT_QPA_PLATFORM=offscreen python3 tests/run_each.py``. Exit code 1 if any file fails."""
import subprocess
import sys
from pathlib import Path

root = Path(__file__).parents[1]
failed = []
for path in sorted((root / "tests").glob("test_*.py")):
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(path)],
                            cwd=root, capture_output=True, text=True, timeout=280)
    last = (result.stdout.strip().splitlines() or ["(no output)"])[-1]
    print(f"{path.name}: {last}", flush=True)
    if result.returncode not in (0, 5):
        failed.append(path.name)
print("FAILED: " + ", ".join(failed) if failed else "all files passed")
sys.exit(1 if failed else 0)
