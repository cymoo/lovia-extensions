"""The extension as lovia sees it: the routes the page calls, the lifespan
that keeps the bot polling, and, in a chat that comes from Telegram, a note
saying so and a tool that sends a file back. All share one
:class:`~lovia_telegram.bridge.Bridge`."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, HTTPException
from lovia import Agent, RunContext, ToolError, UserError, tool
from lovia.plugins import PluginInstance
from lovia.web.extensions import Extension, ExtensionContext
from lovia.workspace import path_permission
from pydantic import BaseModel, Field

from .botapi import UPLOAD_LIMIT, BotAPIError
from .bridge import Bridge

INSTRUCTIONS = """\
## This chat is on Telegram
The user reads your answers in the Telegram app, often on their phone: keep \
them short, and use lists rather than tables. They cannot open files on this \
machine: to give them a file, send it with `send_telegram_file` rather than \
pasting what is in it."""


class TokenIn(BaseModel):
    token: str = Field(min_length=1, max_length=200)


class Place(BaseModel):
    #: A folder's root, as GET /folder lists it; null: the server's own.
    root: str | None = Field(default=None, max_length=4096)


def build(ctx: ExtensionContext) -> Extension:
    bridge = Bridge(ctx.data, ctx.api)
    router = APIRouter()

    @router.get("/status")
    async def status() -> dict[str, Any]:
        return bridge.status()

    @router.post("/token")
    async def set_token(body: TokenIn) -> dict[str, Any]:
        error = await bridge.connect(body.token)
        out = bridge.status()
        if error:
            out["error"] = error
        return out

    @router.post("/disconnect")
    async def disconnect() -> dict[str, Any]:
        await bridge.disconnect()
        return bridge.status()

    async def place() -> dict[str, Any]:
        folders = await bridge.core.folders()
        return {"folder": bridge.core.folder, "folders": [asdict(f) for f in folders]}

    @router.get("/folder")
    async def folder() -> dict[str, Any]:
        return await place()

    @router.post("/folder")
    async def set_folder(body: Place) -> dict[str, Any]:
        try:
            await bridge.core.set_folder(body.root)
        except UserError as exc:
            raise HTTPException(400, str(exc)) from exc
        return await place()

    @tool(
        description=(
            "Send a file to the user on Telegram: an image (sent as a photo) or "
            "any other file, with an optional caption. path is "
            "workspace-relative or absolute, and is read with your own file "
            "permissions."
        ),
        permission=path_permission("read"),
    )
    async def send_telegram_file(
        ctx: RunContext[Any],
        path: Annotated[str, "Workspace-relative or absolute path of the file to send."],
        caption: Annotated[str, "A line of text shown with the file."] = "",
    ) -> str:
        peer = bridge.core.peer_of(ctx.session_id)
        if peer is None:
            raise ToolError(
                "this chat did not come from Telegram, so there is nobody to send the file to",
                hint="tell the user where the file is instead",
            )
        if ctx.workspace is None:
            raise ToolError(
                "this run has no workspace to read the file with",
                hint="start lovia web with a workspace to send files",
            )
        file = await ctx.workspace.read_bytes(path, max_bytes=UPLOAD_LIMIT)
        name = Path(file.path).name or "file"
        try:
            await bridge.send_file(peer, name, file.data, caption)
        except BotAPIError as exc:
            raise ToolError(f"Telegram did not take the file: {exc.description}") from exc
        except httpx.HTTPError as exc:
            raise ToolError(f"could not reach Telegram: {type(exc).__name__}") from exc
        return f"Sent {name} to the user on Telegram."

    @dataclass(frozen=True)
    class OnTelegram:
        """The note and the tool, in a chat that comes from Telegram only: a
        page's chat, or a task's, sees neither."""

        name: str = "telegram"

        async def setup(self, ctx: RunContext[Any]) -> PluginInstance:
            if bridge.core.peer_of(ctx.session_id) is None:
                return PluginInstance()
            return PluginInstance(tools=[send_telegram_file], instructions=INSTRUCTIONS)

    def customize(agent: Agent[Any]) -> Agent[Any]:
        return agent.clone(plugins=[*agent.plugins, OnTelegram()])

    static = Path(__file__).parent / "static"
    return Extension(
        static=static,
        scripts=["view.js"],
        styles=["view.css"],
        router=router,
        lifespan=bridge.lifespan,
        customize=customize,
        needs_setup=bridge.needs_setup,
    )
