"""A starting point: one tool for the assistant, one route, one page.

Copy the directory, rename ``example`` / ``lovia_example`` / ``lovia-example``
everywhere, and delete the fields you do not need: each is optional.
"""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter
from lovia import tool
from lovia.web.extensions import Extension, ExtensionContext

__version__ = "0.1.0"


def extension(ctx: ExtensionContext) -> Extension:
    saved = ctx.data / "notes.json"  # ctx.data is this extension's own, kept across updates

    def load() -> list[str]:
        return json.loads(saved.read_text("utf-8")) if saved.exists() else []

    @tool
    def take_note(text: str) -> str:
        """Add a line to the user's notes page."""
        saved.write_text(json.dumps([*load(), text], ensure_ascii=False), "utf-8")
        return "Noted."

    router = APIRouter()  # served at /ext/example/, behind lovia's own sign-in

    @router.get("/notes")
    async def notes() -> list[str]:
        return load()

    return Extension(
        static=Path(__file__).parent / "static",
        scripts=["view.js"],
        router=router,
        customize=lambda agent: agent.clone(tools=[*agent.tools, take_note]),
    )
