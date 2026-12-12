"""Bookmarks for lovia web: save a message, come back to it from one page.

This module only checks the lovia it was loaded by; :mod:`lovia_bookmarks.app`
builds the extension.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.1"

#: The first lovia whose message actions say where the message is
#: (``msg.entry``), after reading chats by id (``GET /api/sessions?ids=``) and
#: sending ``session_rewound``.
REQUIRES_LOVIA = (0, 9, 454)


def _check_lovia() -> None:
    import lovia
    from lovia.exceptions import UserError

    found = tuple(int(n) for n in re.findall(r"\d+", lovia.__version__)[:3])
    if found < REQUIRES_LOVIA:
        need = ".".join(map(str, REQUIRES_LOVIA))
        raise UserError(
            f"lovia-bookmarks {__version__} does not run on lovia {lovia.__version__}",
            hint=f"it needs lovia {need} or newer: upgrade lovia, then restart lovia web",
        )


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    _check_lovia()
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
