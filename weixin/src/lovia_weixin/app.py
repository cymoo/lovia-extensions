"""The extension as lovia sees it: the routes the page calls, the lifespan
that keeps the connection, and, in a chat that comes from WeChat, a note
saying so and a tool that sends a file back. All share one
:class:`~lovia_weixin.bridge.WeChat`."""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from lovia import Agent, RunContext, ToolError, UserError, tool
from lovia.plugins import PluginInstance
from lovia.web.extensions import Extension, ExtensionContext
from lovia.workspace import path_permission
from pydantic import BaseModel, Field

from .bridge import WeChat
from .ilink import ILinkError

#: What a file sent to WeChat may weigh.
FILE_MAX_BYTES = 100 * 1024 * 1024

INSTRUCTIONS = """\
## This chat is on WeChat
The user reads your answers in WeChat (微信) on their phone, as plain text: \
keep them short, and use no tables or headings. They cannot open files on \
this machine: to give them a file, send it with `send_weixin_file` rather \
than pasting what is in it."""


class Pin(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class Place(BaseModel):
    #: A folder's root, as GET /folder lists it; null: the server's own.
    root: str | None = Field(default=None, max_length=4096)


def build(ctx: ExtensionContext) -> Extension:
    wechat = WeChat(ctx.data, ctx.api)
    router = APIRouter()

    @router.get("/status")
    async def status() -> dict[str, Any]:
        return wechat.status()

    @router.post("/login")
    async def login() -> dict[str, Any]:
        await wechat.start_login()
        return wechat.status()

    @router.post("/login/pin")
    async def login_pin(pin: Pin) -> dict[str, Any]:
        wechat.submit_pin(pin.code)
        return wechat.status()

    @router.post("/login/cancel")
    async def login_cancel() -> dict[str, Any]:
        await wechat.cancel_login()
        return wechat.status()

    @router.post("/logout")
    async def logout() -> dict[str, Any]:
        await wechat.logout()
        return wechat.status()

    async def place() -> dict[str, Any]:
        folders = await wechat.bridge.folders()
        return {"folder": wechat.bridge.folder, "folders": [asdict(f) for f in folders]}

    @router.get("/folder")
    async def folder() -> dict[str, Any]:
        return await place()

    @router.post("/folder")
    async def set_folder(body: Place) -> dict[str, Any]:
        try:
            await wechat.bridge.set_folder(body.root)
        except UserError as exc:
            raise HTTPException(400, str(exc)) from exc
        return await place()

    @tool(
        description=(
            "Send a file to the user on WeChat (微信): an image, a video or any "
            "other file, with an optional caption. path is workspace-relative "
            "or absolute, and is read with your own file permissions."
        ),
        permission=path_permission("read"),
    )
    async def send_weixin_file(
        ctx: RunContext[Any],
        path: Annotated[str, "Workspace-relative or absolute path of the file to send."],
        caption: Annotated[str, "A line of text sent just before the file."] = "",
    ) -> str:
        peer = wechat.bridge.peer_of(ctx.session_id)
        if peer is None:
            raise ToolError(
                "this chat did not come from WeChat, so there is nobody to send the file to",
                hint="tell the user where the file is instead",
            )
        if ctx.workspace is None:
            raise ToolError(
                "this run has no workspace to read the file with",
                hint="start lovia web with a workspace to send files",
            )
        file = await ctx.workspace.read_bytes(path, max_bytes=FILE_MAX_BYTES)
        name = Path(file.path).name or "file"
        try:
            await wechat.send_file(peer, name, file.data, caption)
        except ILinkError as exc:
            raise ToolError(f"WeChat did not take the file: {exc}") from exc
        return f"Sent {name} to the user on WeChat."

    @dataclass(frozen=True)
    class OnWeixin:
        """The note and the tool, in a chat that comes from WeChat only: a
        page's chat, or a task's, sees neither."""

        name: str = "weixin"

        async def setup(self, ctx: RunContext[Any]) -> PluginInstance:
            if wechat.bridge.peer_of(ctx.session_id) is None:
                return PluginInstance()
            return PluginInstance(tools=[send_weixin_file], instructions=INSTRUCTIONS)

    def customize(agent: Agent[Any]) -> Agent[Any]:
        return agent.clone(plugins=[*agent.plugins, OnWeixin()])

    static = Path(__file__).parent / "static"
    return Extension(
        static=static if static.is_dir() else None,
        scripts=["view.js"] if (static / "view.js").is_file() else [],
        styles=["view.css"] if (static / "view.css").is_file() else [],
        router=router,
        lifespan=wechat.lifespan,
        customize=customize,
        needs_setup=lambda: wechat.account is None,
    )
