"""catalog.json, which lovia's Settings → Extensions lists, against the
directories here: every extension in it once, installed by its PyPI name,
with a name, a description and a link to its README in English and Chinese.
Stdlib only: ``python .github/check_catalog.py``.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = "lovia-{}"
HOMEPAGE = "https://github.com/cymoo/lovia-extensions/blob/main/{}/{}"
READMES = {"en": "README.md", "zh": "README-zh.md"}


def problems() -> list[str]:
    entries = json.loads((ROOT / "catalog.json").read_text("utf-8"))["extensions"]
    found: list[str] = []
    ids = [entry.get("id") for entry in entries]
    dirs = {p.parent.name for p in ROOT.glob("*/pyproject.toml")}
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
        for field in ("name", "description"):
            words = entry.get(field) or {}
            for lang in ("en", "zh"):
                if not isinstance(words.get(lang), str) or not words[lang].strip():
                    found.append(f"{name}: no {lang} {field}")
        for lang, readme in READMES.items():
            link = HOMEPAGE.format(name, readme)
            if (entry.get("homepage") or {}).get(lang) != link:
                found.append(f"{name}: {lang} homepage should be {link}")
            if name in dirs and not (ROOT / name / readme).is_file():
                found.append(f"{name}: no {readme}")
    return found


if __name__ == "__main__":
    found = problems()
    for line in found:
        print(f"catalog.json: {line}")
    sys.exit(1 if found else 0)
