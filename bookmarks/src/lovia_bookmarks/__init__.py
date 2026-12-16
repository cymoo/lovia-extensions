"""Bookmarks for lovia web: save a message, come back to it from one page.

:mod:`lovia_bookmarks.app` builds the extension. The lovia it runs on is the
``host`` extra in its pyproject.toml, which lovia checks before importing it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.4"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
