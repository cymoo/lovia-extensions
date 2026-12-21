"""What the pet shows when several things go on (``mood.test.mjs``), and what it
does under the user's hand (``play.test.mjs``), in Node."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

import lovia_pet

HERE = Path(__file__).parent


@pytest.mark.parametrize("name", ["mood", "play"])
def test_logic(tmp_path: Path, name: str) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("no Node")
    # As .mjs: Node takes a bare .js for CommonJS.
    shutil.copy(Path(lovia_pet.__file__).parent / "static" / f"{name}.js", tmp_path / f"{name}.mjs")
    shutil.copy(HERE / f"{name}.test.mjs", tmp_path)
    ran = subprocess.run(
        [node, "--test", str(tmp_path / f"{name}.test.mjs")], capture_output=True, text=True
    )
    assert ran.returncode == 0, ran.stdout + ran.stderr
