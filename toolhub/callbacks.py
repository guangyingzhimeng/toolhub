from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any


MaybeAsync = Awaitable[Any] | Any


class ToolHubCallbacks:
    def __init__(
        self,
        *,
        embed_texts: Callable[[list[str]], MaybeAsync] | None = None,
        vector_search: Callable[[list[float], int, dict[str, Any]], MaybeAsync] | None = None,
        keyword_search: Callable[[str, int, dict[str, Any]], MaybeAsync] | None = None,
        bert_classify: Callable[[dict[str, Any]], MaybeAsync] | None = None,
        rerank: Callable[[list[dict[str, Any]], dict[str, Any]], MaybeAsync] | None = None,
        permission_check: Callable[[dict[str, Any], dict[str, Any]], MaybeAsync] | None = None,
        on_feedback: Callable[[dict[str, Any]], MaybeAsync] | None = None,
    ) -> None:
        self.embed_texts = embed_texts
        self.vector_search = vector_search
        self.keyword_search = keyword_search
        self.bert_classify = bert_classify
        self.rerank = rerank
        self.permission_check = permission_check
        self.on_feedback = on_feedback

