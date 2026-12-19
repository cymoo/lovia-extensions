"""A cat on lovia web's page that shows when a chat needs you.

It is only a page script: no tools for the assistant, no routes, no data on
the server.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.0"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from lovia.web.extensions import Extension

    return Extension(
        static=Path(__file__).parent / "static", scripts=["pet.js"], styles=["pet.css"]
    )


__all__ = ["__version__", "extension"]
