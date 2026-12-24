"""`make test-batches` (part of `make release`) runs its batches at the same time.

One after another the four batches took 40 minutes on a Mac that has the cores for all of them.
Every line of their output begins with the number of its batch; one failure fails the target, and
the other batches run to their end.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

# Each of the first two waits for the other: they pass only when both batches run at once.
WAITS = """import time
from pathlib import Path

HERE = Path(__file__).parent


def test_{mine}():
    (HERE / "{mine}.started").touch()
    until = time.monotonic() + 90
    while not (HERE / "{other}.started").exists():
        assert time.monotonic() < until, "the other batch did not begin"
        time.sleep(0.05)
"""


@pytest.mark.skipif(shutil.which("make") is None, reason="needs make")
def test_batches_run_at_once_and_one_failure_fails_the_target(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / ".github" / "release").mkdir(parents=True)
    shutil.copy(ROOT / "Makefile", tmp_path)
    shutil.copy(ROOT / ".github" / "release" / "run_test_batch.py", tmp_path / ".github" / "release")
    (tmp_path / "tests" / "test_a.py").write_text(WAITS.format(mine="a", other="b"), encoding="utf-8")
    (tmp_path / "tests" / "test_b.py").write_text(WAITS.format(mine="b", other="a"), encoding="utf-8")
    (tmp_path / "tests" / "test_c.py").write_text(
        "def test_c():\n    print('字' * 3)\n    assert False, 'as it should'\n", encoding="utf-8"
    )
    (tmp_path / "tests" / "test_d.py").write_text("def test_d():\n    pass\n", encoding="utf-8")
    # Under `make test-batches` itself: what that make tells its own children is not for this one.
    env = {name: value for name, value in os.environ.items() if not name.startswith(("MAKE", "MFLAGS"))}

    def run(batches: int):
        results = tmp_path / f"results-{batches}"
        for started in (tmp_path / "tests").glob("*.started"):
            started.unlink()
        done = subprocess.run(
            [
                "make",
                "test-batches",
                f"PYTHON={sys.executable}",
                f"BATCHES={batches}",
                f"PUDGE_TEST_RESULTS_DIR={results}",
            ],
            cwd=tmp_path,
            env=env,
            capture_output=True,
            text=True,
            timeout=300,
        )
        rows = {}
        for summary in sorted(results.glob("batch-*/summary.json")):
            for row in json.loads(summary.read_text(encoding="utf-8"))["files"]:
                rows[row["path"]] = row["returncode"]
        return done, rows

    done, rows = run(4)
    out = done.stdout + done.stderr
    assert done.returncode != 0, out
    assert {path: code == 0 for path, code in rows.items()} == {
        "tests/test_a.py": True,
        "tests/test_b.py": True,
        "tests/test_c.py": False,
        "tests/test_d.py": True,
    }, out
    assert "3| FAILED tests/test_c.py::test_c - AssertionError: as it should" in done.stdout
    assert all(f"{number}| Batch {number}/4: 1 files" in done.stdout for number in range(1, 5))

    (tmp_path / "tests" / "test_c.py").unlink()
    done, rows = run(3)
    assert done.returncode == 0 and set(rows.values()) == {0} and len(rows) == 3, done.stdout + done.stderr
