"""Genie talks to Twiggy through the real MCP protocol (Streamable HTTP + bearer token), exactly like any
third-party assistant would. No shortcuts into the service layer."""
from __future__ import annotations

import json
from contextlib import AsyncExitStack
from typing import Any

from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client


class McpToolbox:
    def __init__(self, url: str, token: str):
        self.url, self.token = url, token
        self._stack = AsyncExitStack()
        self.session: ClientSession | None = None
        self.tools: list[Any] = []

    async def __aenter__(self) -> "McpToolbox":
        r, w, _ = await self._stack.enter_async_context(
            streamablehttp_client(self.url, headers={"Authorization": f"Bearer {self.token}"}))
        self.session = await self._stack.enter_async_context(ClientSession(r, w))
        await self.session.initialize()
        self.tools = (await self.session.list_tools()).tools
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.aclose()

    async def call(self, name: str, args: dict) -> tuple[bool, dict]:
        """Returns (is_error, payload). Errors are parsed into {code, message, details?}."""
        assert self.session
        res = await self.session.call_tool(name, args)
        if res.isError:
            text = res.content[0].text if res.content else ""
            body = text.split(": ", 1)[1] if text.startswith("Error executing") and ": " in text else text
            try:
                return True, json.loads(body)
            except Exception:
                return True, {"code": "TOOL_ERROR", "message": text[:300]}
        return False, res.structuredContent or {}
