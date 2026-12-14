"""WeChat for lovia web: talk to the assistant from a WeChat chat.

This module only checks the lovia it was loaded by; :mod:`lovia_weixin.app`
builds the extension, and imports what an older lovia does not have.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.2.4"

#: The first lovia whose extensions this one is written against: it has
#: ``lovia.web.bridge`` with a folder for new chats, Settings → Extensions
#: opens the page, and the page's form controls (``lv-input``) are public.
REQUIRES_LOVIA = (0, 9, 478)


def _check_lovia() -> None:
    import lovia
    from lovia.exceptions import UserError

    found = tuple(int(n) for n in re.findall(r"\d+", lovia.__version__)[:3])
    if found < REQUIRES_LOVIA:
        need = ".".join(map(str, REQUIRES_LOVIA))
        raise UserError(
            f"lovia-weixin {__version__} does not run on lovia {lovia.__version__}",
            hint=f"it needs lovia {need} or newer: upgrade lovia, then restart lovia web",
        )


def extension(ctx: ExtensionContext) -> Extension:
    """The ``lovia.web.extensions`` entry point."""
    _check_lovia()
    from .app import build

    return build(ctx)


__all__ = ["__version__", "extension"]
