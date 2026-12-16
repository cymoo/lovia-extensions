"""To-dos for lovia web: what you said you would do, from every chat, on one page.

:mod:`lovia_todos.app` builds the extension. The lovia it runs on is the
``host`` extra in its pyproject.toml, which lovia checks before importing it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.10"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
