from __future__ import annotations

from collections import defaultdict, deque
from typing import Any


class InMemoryToolMemory:
    def __init__(self) -> None:
        self.active_tools: dict[str, dict[str, float]] = defaultdict(dict)
        self.failed_tools: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        self.intent_stack: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=10))
        self.tool_chain: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=20))

    @classmethod
    def from_config(cls, config: object) -> "InMemoryToolMemory":
        return cls()

    def get_active_tools(self, session_id: str, top_k: int = 10) -> dict[str, float]:
        tools = self.active_tools.get(session_id, {})
        return dict(sorted(tools.items(), key=lambda item: item[1], reverse=True)[:top_k])

    def record_feedback(
        self,
        *,
        session_id: str,
        tool_id: str,
        event: str,
        failure_reason: str | None = None,
    ) -> None:
        delta = {
            "retrieved_not_used": -0.5,
            "selected_schema_failed": -1.0,
            "call_success_unused": -1.5,
            "call_success_used_in_answer": 2.0,
            "user_rejected_tool": -3.0,
        }.get(event, 0.0)
        current = self.active_tools[session_id].get(tool_id, 0.0)
        self.active_tools[session_id][tool_id] = current + delta
        self.tool_chain[session_id].append(tool_id)
        if failure_reason:
            self.failed_tools[session_id][tool_id] = {
                "event": event,
                "reason": failure_reason,
            }


class RedisToolMemory(InMemoryToolMemory):
    def __init__(self, url: str | None = None) -> None:
        super().__init__()
        self.url = url

    @classmethod
    def from_config(cls, config: object) -> "RedisToolMemory":
        redis = getattr(config, "redis", None)
        return cls(url=getattr(redis, "redis_url", None))
