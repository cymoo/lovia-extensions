"""Phone notifications for lovia web: a push through ntfy, Bark or a webhook
when a reply is ready, a run failed, or the assistant waits for you.

:mod:`lovia_notify.app` builds the extension. The lovia it runs on is the
``host`` extra in its pyproject.toml, which lovia checks before importing it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.7"


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
