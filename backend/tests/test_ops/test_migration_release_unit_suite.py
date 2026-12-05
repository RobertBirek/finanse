"""Keep the recovered migration safety suite in ordinary CI collection."""

import subprocess
import sys
from pathlib import Path


def test_release_and_migration_safety_suite() -> None:
    directory = Path(__file__).resolve().parents[3] / "ops/one-command"
    result = subprocess.run(
        [sys.executable, "-B", "-m", "unittest", "discover", "-s", str(directory), "-p", "test_release.py"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
