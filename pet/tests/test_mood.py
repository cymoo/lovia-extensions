"""What the pet shows when several things go on: ``mood.test.mjs``, in Node."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import lovia_pet

HERE = Path(__file__).parent


def test_mood(tmp_path: Path) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("no Node")
    # As .mjs: Node takes a bare .js for CommonJS.
    shutil.copy(Path(lovia_pet.__file__).parent / "static" / "mood.js", tmp_path / "mood.mjs")
    shutil.copy(HERE / "mood.test.mjs", tmp_path)
    ran = subprocess.run(
        [node, "--test", str(tmp_path / "mood.test.mjs")], capture_output=True, text=True
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
