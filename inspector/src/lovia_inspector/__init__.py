"""Run inspector for lovia web: what the model was sent on each call of a
chat's runs, and what changed since the call before.

:mod:`lovia_inspector.app` builds the extension. The lovia it runs on is the
``host`` extra in its pyproject.toml, which lovia checks before importing it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.2.1"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
