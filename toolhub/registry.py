from __future__ import annotations

from collections.abc import Iterable

from .schemas import ToolCard, ToolStatus


class InMemoryRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, ToolCard] = {}

    def register(self, tool: ToolCard) -> ToolCard:
        existing = self._tools.get(tool.tool_id)
        if existing:
            tool.version = existing.version + 1
        self._tools[tool.tool_id] = tool
        return tool

    def get(self, tool_id: str) -> ToolCard | None:
        return self._tools.get(tool_id)

    def list_tools(self, *, include_disabled: bool = False) -> list[ToolCard]:
        tools = list(self._tools.values())
        if include_disabled:
            return tools
        return [
            tool
            for tool in tools
            if tool.status not in {ToolStatus.DISABLED, ToolStatus.DEPRECATED}
        ]

    def set_status(self, tool_id: str, status: ToolStatus | str) -> ToolCard:
        tool = self._tools[tool_id]
        tool.status = ToolStatus(status)
        return tool

    def extend(self, tools: Iterable[ToolCard]) -> None:
        for tool in tools:
            self.register(tool)

