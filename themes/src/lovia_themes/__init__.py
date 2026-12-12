"""Colour themes for lovia web: whole palettes, each in light and dark.

All of it is on the page: a script that registers the palettes, picked in
Settings → Appearance, and a stylesheet that sets lovia's public tokens under
``data-lv-palette``. Nothing runs here.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.1"

#: The first lovia with palettes (``lovia.registerPalette``).
REQUIRES_LOVIA = (0, 9, 456)


def _check_lovia() -> None:
    import lovia
    from lovia.exceptions import UserError

    found = tuple(int(n) for n in re.findall(r"\d+", lovia.__version__)[:3])
    if found < REQUIRES_LOVIA:
        need = ".".join(map(str, REQUIRES_LOVIA))
        raise UserError(
            f"lovia-themes {__version__} does not run on lovia {lovia.__version__}",
            hint=f"it needs lovia {need} or newer: upgrade lovia, then restart lovia web",
        )


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    _check_lovia()
    from lovia.web.extensions import Extension

    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["themes.js"],
        styles=["themes.css"],
    )


__all__ = ["__version__", "extension"]
