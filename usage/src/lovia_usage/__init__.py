"""Token usage for lovia web: how many tokens the assistant used, by day, by
model and by chat, with costs from prices the user enters.

:mod:`lovia_usage.app` builds the extension. The lovia it runs on is the
``host`` extra in its pyproject.toml, which lovia checks before importing it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.3"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
