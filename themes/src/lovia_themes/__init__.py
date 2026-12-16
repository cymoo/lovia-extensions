"""Colour themes for lovia web: whole palettes, each in light and dark.

All of it is on the page: a script that registers the palettes, picked in
Settings → Appearance, and a stylesheet that sets lovia's public tokens under
``data-lv-palette``. Nothing runs here.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.3"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from lovia.web.extensions import Extension

    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["themes.js"],
        styles=["themes.css"],
    )


__all__ = ["__version__", "extension"]
