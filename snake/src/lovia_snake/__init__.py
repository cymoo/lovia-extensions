"""Snake for lovia web: a game to play while the assistant works.

A port of Pi's example extension (MIT, see NOTICE). It is only a page: no
tools for the assistant, no routes, no data on the server.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.2"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from lovia.web.extensions import Extension

    return Extension(
        static=Path(__file__).parent / "static", scripts=["view.js"], styles=["snake.css"]
    )


__all__ = ["__version__", "extension"]
