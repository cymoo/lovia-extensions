"""The extension as lovia sees it: the routes the page calls, the lifespan
that keeps the connection, and a tool that sends a file back to WeChat. All
three share one :class:`~lovia_weixin.bridge.Bridge`."""

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter
from lovia import Agent, RunContext, ToolError, tool
from lovia.web.extensions import Extension, ExtensionContext
from lovia.workspace.tools import path_permission
from pydantic import BaseModel, Field

from .bridge import Bridge
from .ilink import ILinkError

#: What a file sent to WeChat may weigh.
FILE_MAX_BYTES = 100 * 1024 * 1024


class Pin(BaseModel):
    code: str = Field(min_length=1, max_length=32)


def build(ctx: ExtensionContext) -> Extension:
    bridge = Bridge(ctx.data, ctx.api)
    router = APIRouter()

    @router.get("/status")
    async def status() -> dict[str, Any]:
        return bridge.status()

    @router.post("/login")
    async def login() -> dict[str, Any]:
        await bridge.start_login()
        return bridge.status()

    @router.post("/login/pin")
    async def login_pin(pin: Pin) -> dict[str, Any]:
        bridge.submit_pin(pin.code)
        return bridge.status()

    @router.post("/login/cancel")
    async def login_cancel() -> dict[str, Any]:
        await bridge.cancel_login()
        return bridge.status()

    @router.post("/logout")
    async def logout() -> dict[str, Any]:
        await bridge.logout()
        return bridge.status()

    @tool(
        description=(
            "Send a file to the user on WeChat (微信): an image, a video or any "
            "other file, with an optional caption.\n"
            "- Only for a chat that comes from WeChat, where the user reads "
            "your answers in the WeChat app and cannot open files on this "
            "machine. In any other chat it fails: name the file's path in "
            "your answer instead.\n"
            "- path is workspace-relative or absolute, and is read with your "
            "own file permissions."
        ),
        permission=path_permission("read"),
    )
    async def send_weixin_file(
        ctx: RunContext[Any],
        path: Annotated[str, "Workspace-relative or absolute path of the file to send."],
        caption: Annotated[str, "A line of text sent just before the file."] = "",
    ) -> str:
        peer = bridge.peer_of(ctx.session_id)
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
            await bridge.send_file(peer, name, file.data, caption)
        except ILinkError as exc:
            raise ToolError(f"WeChat did not take the file: {exc}") from exc
        return f"Sent {name} to the user on WeChat."

    def customize(agent: Agent[Any]) -> Agent[Any]:
        # The assistant's background child talks to no one on WeChat.
        if agent.name.endswith(".sub"):
            return agent
        return agent.clone(tools=[*agent.tools, send_weixin_file])

    static = Path(__file__).parent / "static"
    return Extension(
        static=static if static.is_dir() else None,
        scripts=["view.js"] if (static / "view.js").is_file() else [],
        router=router,
        lifespan=bridge.lifespan,
        customize=customize,
    )
