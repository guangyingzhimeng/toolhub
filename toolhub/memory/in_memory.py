from __future__ import annotations

from collections import defaultdict, deque
from math import exp, log
from time import time
from typing import Any


class InMemoryToolMemory:
    def __init__(
        self,
        *,
        max_tools_per_session: int = 50,
        decay_window_seconds: int = 1800,
    ) -> None:
        self.max_tools_per_session = max_tools_per_session
        self.decay_window_seconds = decay_window_seconds
        self.active_tools: dict[str, dict[str, float]] = defaultdict(dict)
        self.failed_tools: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
        self.intent_stack: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=10))
        self.tool_chain: dict[str, deque[str]] = defaultdict(lambda: deque(maxlen=20))
        self.tool_hits: dict[str, dict[str, int]] = defaultdict(dict)
        self.tool_last_used: dict[str, dict[str, float]] = defaultdict(dict)
        self.tool_successes: dict[str, dict[str, int]] = defaultdict(dict)
        self.tool_failures: dict[str, dict[str, int]] = defaultdict(dict)

    @classmethod
    def from_config(cls, config: object) -> "InMemoryToolMemory":
        return cls()

    def get_active_tools(self, session_id: str, top_k: int = 10) -> dict[str, float]:
        scores = self.get_session_scores(session_id)
        return dict(sorted(scores.items(), key=lambda item: item[1], reverse=True)[:top_k])

    def get_session_scores(
        self,
        session_id: str,
        *,
        categories_by_tool: dict[str, list[str]] | None = None,
        active_categories: list[str] | None = None,
    ) -> dict[str, float]:
        tool_ids = set(self.active_tools.get(session_id, {}))
        tool_ids.update(self.tool_hits.get(session_id, {}))
        tool_ids.update(self.tool_last_used.get(session_id, {}))
        if not tool_ids:
            return {}

        max_hits = max(self.tool_hits.get(session_id, {}).values() or [1])
        now = time()
        scores = {}
        for tool_id in tool_ids:
            scores[tool_id] = self._memory_score(
                session_id=session_id,
                tool_id=tool_id,
                now=now,
                max_hits=max_hits,
                categories_by_tool=categories_by_tool or {},
                active_categories=active_categories or [],
            )
        return scores

    def record_feedback(
        self,
        *,
        session_id: str,
        tool_id: str,
        event: str,
        failure_reason: str | None = None,
    ) -> None:
        now = time()
        delta = {
            "retrieved_not_used": -0.5,
            "selected_schema_failed": -1.0,
            "call_success_unused": -1.5,
            "call_success_used_in_answer": 2.0,
            "user_rejected_tool": -3.0,
        }.get(event, 0.0)
        current = self.active_tools[session_id].get(tool_id, 0.0)
        self.active_tools[session_id][tool_id] = current + delta
        self.tool_hits[session_id][tool_id] = self.tool_hits[session_id].get(tool_id, 0) + 1
        self.tool_last_used[session_id][tool_id] = now
        self.tool_chain[session_id].append(tool_id)
        if event == "call_success_used_in_answer":
            self.tool_successes[session_id][tool_id] = (
                self.tool_successes[session_id].get(tool_id, 0) + 1
            )
        if failure_reason or event in {
            "selected_schema_failed",
            "call_success_unused",
            "user_rejected_tool",
        }:
            self.tool_failures[session_id][tool_id] = (
                self.tool_failures[session_id].get(tool_id, 0) + 1
            )
        if failure_reason:
            self.failed_tools[session_id][tool_id] = {
                "event": event,
                "reason": failure_reason,
            }
        self._evict_if_needed(session_id)

    def _memory_score(
        self,
        *,
        session_id: str,
        tool_id: str,
        now: float,
        max_hits: int,
        categories_by_tool: dict[str, list[str]],
        active_categories: list[str],
    ) -> float:
        last_used = self.tool_last_used.get(session_id, {}).get(tool_id, 0.0)
        age = max(now - last_used, 0.0) if last_used else self.decay_window_seconds * 2
        recency_score = exp(-age / max(self.decay_window_seconds, 1))

        hit_count = self.tool_hits.get(session_id, {}).get(tool_id, 0)
        frequency_score = log(1 + hit_count) / max(log(1 + max_hits), 1e-9)

        success_count = self.tool_successes.get(session_id, {}).get(tool_id, 0)
        failure_count = self.tool_failures.get(session_id, {}).get(tool_id, 0)
        total = max(success_count + failure_count, 1)
        success_score = success_count / total
        failure_penalty = failure_count / total

        tool_categories = set(categories_by_tool.get(tool_id, []))
        intent_categories = set(active_categories)
        intent_match_score = 1.0 if tool_categories.intersection(intent_categories) else 0.0

        score = (
            0.35 * recency_score
            + 0.25 * frequency_score
            + 0.20 * success_score
            + 0.15 * intent_match_score
            - 0.20 * failure_penalty
        )
        base_score = self.active_tools.get(session_id, {}).get(tool_id, 0.0)
        return max(0.0, min(1.0, score + max(base_score, 0.0) * 0.05))

    def _evict_if_needed(self, session_id: str) -> None:
        scores = self.get_session_scores(session_id)
        overflow = len(scores) - self.max_tools_per_session
        if overflow <= 0:
            return
        evicted = [
            tool_id
            for tool_id, _score in sorted(scores.items(), key=lambda item: item[1])[:overflow]
        ]
        stores = [
            self.active_tools,
            self.failed_tools,
            self.tool_hits,
            self.tool_last_used,
            self.tool_successes,
            self.tool_failures,
        ]
        for tool_id in evicted:
            for store in stores:
                store.get(session_id, {}).pop(tool_id, None)


class RedisToolMemory(InMemoryToolMemory):
    def __init__(self, url: str | None = None) -> None:
        super().__init__()
        self.url = url

    @classmethod
    def from_config(cls, config: object) -> "RedisToolMemory":
        redis = getattr(config, "redis", None)
        return cls(url=getattr(redis, "redis_url", None))
