"""Snake for lovia web: a game to play while the assistant works.

A port of Pi's example extension (MIT, see NOTICE). It is only a page: no
tools for the assistant, no routes, no data on the server.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.1"

#: The first lovia whose extensions this one is written against.
REQUIRES_LOVIA = (0, 9, 446)


def _check_lovia() -> None:
    import lovia
    from lovia.exceptions import UserError

    found = tuple(int(n) for n in re.findall(r"\d+", lovia.__version__)[:3])
    if found < REQUIRES_LOVIA:
        need = ".".join(map(str, REQUIRES_LOVIA))
        raise UserError(
            f"lovia-snake {__version__} does not run on lovia {lovia.__version__}",
            hint=f"it needs lovia {need} or newer: upgrade lovia, then restart lovia web",
        )


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    _check_lovia()
    from lovia.web.extensions import Extension

    return Extension(
        static=Path(__file__).parent / "static", scripts=["view.js"], styles=["snake.css"]
    )


__all__ = ["__version__", "extension"]
