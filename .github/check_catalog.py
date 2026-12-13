"""catalog.json, which lovia's Settings → Extensions lists, against the
directories here: every extension in it once, from its own folder, with
words in English and Chinese. Stdlib only: ``python .github/check_catalog.py``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "https://github.com/cymoo/lovia-extensions/tree/main/{}"
NOT_LISTED = {"template"}


def problems() -> list[str]:
    entries = json.loads((ROOT / "catalog.json").read_text("utf-8"))["extensions"]
    found: list[str] = []
    ids = [entry.get("id") for entry in entries]
    dirs = {p.parent.name for p in ROOT.glob("*/pyproject.toml")} - NOT_LISTED
    for name in sorted({i for i in ids if ids.count(i) > 1}):
        found.append(f"{name}: listed more than once")
    for name in sorted(dirs - set(ids)):
        found.append(f"{name}: a directory here, not in catalog.json")
    for entry in entries:
        name = entry.get("id")
        if name not in dirs:
            found.append(f"{name}: in catalog.json, no such extension here")
        if entry.get("source") != SOURCE.format(name):
            found.append(f"{name}: source should be {SOURCE.format(name)}")
        words = entry.get("description") or {}
        for lang in ("en", "zh"):
            if not isinstance(words.get(lang), str) or not words[lang].strip():
                found.append(f"{name}: no {lang} description")
    return found


if __name__ == "__main__":
    found = problems()
    for line in found:
        print(f"catalog.json: {line}")
    sys.exit(1 if found else 0)
