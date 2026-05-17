from __future__ import annotations

import asyncio
import inspect
import re
import uuid
from collections import defaultdict
from collections.abc import Callable
from typing import Any, Literal

from pydantic import BaseModel

from .callbacks import ToolHubCallbacks
from .config import ToolHubConfig
from .memory import InMemoryToolMemory
from .rankers import FusionRanker
from .registry import InMemoryRegistry
from .retrievers import HttpBertCategoryGate
from .schemas import RetrieveResult, RetrievedTool, ToolCard, ToolEndpoint, ToolStatus


class ToolHub:
    def __init__(
        self,
        *,
        config: ToolHubConfig | None = None,
        registry: InMemoryRegistry | None = None,
        memory: InMemoryToolMemory | None = None,
        category_gate: HttpBertCategoryGate | None = None,
        ranker: FusionRanker | None = None,
        callbacks: ToolHubCallbacks | None = None,
        vector_index: Any | None = None,
        keyword_index: Any | None = None,
    ) -> None:
        self.config = config or ToolHubConfig()
        self.registry = registry or InMemoryRegistry()
        self.memory = memory or InMemoryToolMemory()
        self.category_gate = category_gate or HttpBertCategoryGate.from_config(self.config)
        self.ranker = ranker or FusionRanker.from_config(self.config)
        self.callbacks = callbacks or ToolHubCallbacks()
        self.vector_index = vector_index
        self.keyword_index = keyword_index

    @classmethod
    def from_config(
        cls,
        config: ToolHubConfig | dict[str, Any],
        *,
        callbacks: ToolHubCallbacks | None = None,
        **components: Any,
    ) -> "ToolHub":
        parsed_config = (
            config if isinstance(config, ToolHubConfig) else ToolHubConfig.from_dict(config)
        )
        return cls(config=parsed_config, callbacks=callbacks, **components)

    def register_tool(
        self,
        *,
        tool_id: str,
        name: str,
        description: str,
        display_name: str | None = None,
        category: list[str] | None = None,
        capabilities: list[str] | None = None,
        aliases: list[str] | None = None,
        examples: list[str] | None = None,
        input_schema: dict[str, Any] | None = None,
        output_schema: dict[str, Any] | None = None,
        input_schema_summary: str | None = None,
        endpoint: ToolEndpoint | dict[str, Any] | None = None,
        risk_level: Literal["read", "write", "high-risk-write"] = "read",
        permissions: list[str] | None = None,
        status: ToolStatus | str = ToolStatus.AVAILABLE,
    ) -> ToolCard:
        schema = input_schema or {}
        tool = ToolCard(
            tool_id=tool_id,
            name=name,
            display_name=display_name,
            description=description,
            category=category or [],
            capabilities=capabilities or [],
            aliases=aliases or [],
            examples=examples or [],
            input_schema=schema,
            output_schema=output_schema or {},
            input_schema_summary=input_schema_summary or self._summarize_schema(schema),
            endpoint=endpoint,
            risk_level=risk_level,
            permissions=permissions or [],
            status=ToolStatus(status),
        )
        return self.registry.register(tool)

    def tool(
        self,
        *,
        tool_id: str,
        display_name: str | None = None,
        description: str,
        category: list[str] | None = None,
        capabilities: list[str] | None = None,
        risk_level: Literal["read", "write", "high-risk-write"] = "read",
        permissions: list[str] | None = None,
    ) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
        def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
            input_schema = self._schema_from_callable(func)
            self.register_tool(
                tool_id=tool_id,
                name=func.__name__,
                display_name=display_name,
                description=description,
                category=category,
                capabilities=capabilities,
                input_schema=input_schema,
                endpoint={"type": "local", "method": func.__name__},
                risk_level=risk_level,
                permissions=permissions,
            )
            return func

        return decorator

    def describe_tool(self, tool_id: str) -> ToolCard:
        tool = self.registry.get(tool_id)
        if not tool:
            raise KeyError(f"tool not found: {tool_id}")
        return tool

    def set_tool_status(self, tool_id: str, status: ToolStatus | str) -> ToolCard:
        return self.registry.set_status(tool_id, status)

    def retrieve(
        self,
        query: str,
        *,
        session_id: str | None = None,
        context_summary: str | None = None,
        top_k: int | None = None,
        include_schema: bool = False,
        schema_mode: Literal["none", "summary", "full"] | None = None,
        filters: dict[str, Any] | None = None,
        enable_reflection: bool | None = None,
    ) -> RetrieveResult:
        del enable_reflection
        trace_id = f"tr_{uuid.uuid4().hex[:12]}"
        top_k = top_k or self.config.retrieval.top_k
        schema_mode = self._resolve_schema_mode(include_schema, schema_mode)
        filters = filters or {}
        tools = self._filter_tools(self.registry.list_tools(), filters)
        category_scores = self._category_scores(
            query=query,
            context_summary=context_summary,
            session_id=session_id,
            tools=tools,
        )
        categories_by_tool = {tool.tool_id: tool.category for tool in tools}
        active_categories = [
            category
            for category, _score in sorted(
                category_scores.items(), key=lambda item: item[1], reverse=True
            )[:4]
        ]
        if hasattr(self.memory, "get_session_scores"):
            session_scores = self.memory.get_session_scores(
                session_id or "",
                categories_by_tool=categories_by_tool,
                active_categories=active_categories,
            )
        else:
            session_scores = self.memory.get_active_tools(session_id or "", top_k=10)
        candidates = self._build_candidates(
            query=query,
            tools=tools,
            category_scores=category_scores,
            session_scores=session_scores,
            filters=filters,
        )
        ranked = self._rerank_if_needed(candidates, query, top_k)
        retrieved_tools = [
            self._to_retrieved_tool(candidate, schema_mode=schema_mode)
            for candidate in ranked
        ]
        return RetrieveResult(tools=retrieved_tools, trace_id=trace_id)

    async def aretrieve(self, *args: Any, **kwargs: Any) -> RetrieveResult:
        return await asyncio.to_thread(self.retrieve, *args, **kwargs)

    def feedback(
        self,
        *,
        session_id: str,
        tool_id: str,
        event: str,
        failure_reason: str | None = None,
        trace_id: str | None = None,
    ) -> None:
        payload = {
            "session_id": session_id,
            "tool_id": tool_id,
            "event": event,
            "failure_reason": failure_reason,
            "trace_id": trace_id,
        }
        self.memory.record_feedback(
            session_id=session_id,
            tool_id=tool_id,
            event=event,
            failure_reason=failure_reason,
        )
        if self.callbacks.on_feedback:
            self._run_maybe_async(self.callbacks.on_feedback(payload))

    def _build_candidates(
        self,
        *,
        query: str,
        tools: list[ToolCard],
        category_scores: dict[str, float],
        session_scores: dict[str, float],
        filters: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if self.callbacks.vector_search and self.callbacks.embed_texts:
            callback_candidates = self._callback_vector_candidates(query, filters)
            if callback_candidates:
                return callback_candidates

        keyword_candidates = self._keyword_candidates(query, tools)
        candidates: list[dict[str, Any]] = []
        for tool in tools:
            keyword_score = keyword_candidates.get(tool.tool_id, 0.0)
            category_score = max(
                [category_scores.get(category, 0.0) for category in tool.category] or [0.0]
            )
            session_score = min(max(session_scores.get(tool.tool_id, 0.0), 0.0), 1.0)
            vector_score = keyword_score
            if keyword_score <= 0 and category_score <= 0 and session_score <= 0:
                continue
            candidates.append(
                {
                    "tool": tool,
                    "vector_score": vector_score,
                    "keyword_score": keyword_score,
                    "category_score": category_score,
                    "session_score": session_score,
                }
            )
        if not candidates:
            candidates = [
                {
                    "tool": tool,
                    "vector_score": 0.0,
                    "keyword_score": 0.0,
                    "category_score": 0.0,
                    "session_score": 0.0,
                }
                for tool in tools
            ]
        return candidates

    def _callback_vector_candidates(
        self, query: str, filters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        vectors = self._run_maybe_async(self.callbacks.embed_texts([query]))
        if not vectors:
            return []
        raw = self._run_maybe_async(
            self.callbacks.vector_search(
                vectors[0],
                self.config.retrieval.candidate_k,
                filters,
            )
        )
        candidates = []
        for item in raw or []:
            tool_id = item.get("tool_id")
            tool = self.registry.get(tool_id) if tool_id else None
            if tool:
                candidates.append(
                    {
                        "tool": tool,
                        "vector_score": float(item.get("score", 0.0)),
                        "keyword_score": 0.0,
                        "category_score": 0.0,
                        "session_score": 0.0,
                    }
                )
        return candidates

    def _category_scores(
        self,
        *,
        query: str,
        context_summary: str | None,
        session_id: str | None,
        tools: list[ToolCard],
    ) -> dict[str, float]:
        categories = sorted({category for tool in tools for category in tool.category})
        if self.callbacks.bert_classify:
            payload = {
                "query": query,
                "context_summary": context_summary,
                "session_id": session_id,
                "candidate_categories": categories,
                "top_k": 4,
                "threshold": self.config.retrieval.threshold,
            }
            response = self._run_maybe_async(self.callbacks.bert_classify(payload))
        else:
            response = self.category_gate.classify(
                query=query,
                context_summary=context_summary,
                session_id=session_id,
                candidate_categories=categories,
                top_k=4,
                threshold=self.config.retrieval.threshold,
            )
        return {
            item["category"]: float(item.get("score", 0.0))
            for item in response.get("categories", [])
            if "category" in item
        }

    def _keyword_candidates(self, query: str, tools: list[ToolCard]) -> dict[str, float]:
        if self.callbacks.keyword_search:
            raw = self._run_maybe_async(
                self.callbacks.keyword_search(
                    query,
                    self.config.retrieval.candidate_k,
                    {},
                )
            )
            return {
                item["tool_id"]: float(item.get("score", 0.0))
                for item in raw or []
                if "tool_id" in item
            }

        query_tokens = self._tokens(query)
        if not query_tokens:
            return {}
        scores = {}
        for tool in tools:
            text = tool.searchable_text()
            matches = sum(1 for token in query_tokens if token in text)
            if matches:
                scores[tool.tool_id] = matches / len(query_tokens)
        return scores

    def _rerank_if_needed(
        self, candidates: list[dict[str, Any]], query: str, top_k: int
    ) -> list[dict[str, Any]]:
        ranked = self.ranker.rank(candidates, top_k=max(top_k, self.config.retrieval.candidate_k))
        if not self.callbacks.rerank:
            return ranked[:top_k]
        raw_candidates = [
            {
                **candidate["tool"].compact_dict("summary"),
                "score": candidate["score"],
                "score_breakdown": candidate["score_breakdown"],
            }
            for candidate in ranked
        ]
        callback_ranked = self._run_maybe_async(
            self.callbacks.rerank(raw_candidates, {"query": query, "top_k": top_k})
        )
        if not callback_ranked:
            return ranked[:top_k]
        by_id = {candidate["tool"].tool_id: candidate for candidate in ranked}
        ordered = [
            by_id[item["tool_id"]]
            for item in callback_ranked
            if item.get("tool_id") in by_id
        ]
        return ordered[:top_k]

    def _to_retrieved_tool(
        self,
        candidate: dict[str, Any],
        *,
        schema_mode: Literal["none", "summary", "full"],
    ) -> RetrievedTool:
        tool: ToolCard = candidate["tool"]
        data = tool.compact_dict(schema_mode)
        return RetrievedTool(
            **data,
            score=float(candidate.get("score", 0.0)),
            score_breakdown=candidate.get("score_breakdown", {}),
        )

    def _filter_tools(
        self, tools: list[ToolCard], filters: dict[str, Any]
    ) -> list[ToolCard]:
        statuses = set(filters.get("status", []))
        categories = set(filters.get("categories", []))
        risk_levels = set(filters.get("risk_levels", []))

        filtered = []
        for tool in tools:
            if statuses and tool.status.value not in statuses:
                continue
            if categories and not categories.intersection(tool.category):
                continue
            if risk_levels and tool.risk_level not in risk_levels:
                continue
            filtered.append(tool)
        return filtered

    def _resolve_schema_mode(
        self,
        include_schema: bool,
        schema_mode: Literal["none", "summary", "full"] | None,
    ) -> Literal["none", "summary", "full"]:
        if schema_mode:
            return schema_mode
        if include_schema:
            return "full"
        return self.config.retrieval.schema_mode

    def _summarize_schema(self, schema: dict[str, Any]) -> str:
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        names = list(dict.fromkeys([*required, *properties.keys()]))
        return ", ".join(names)

    def _schema_from_callable(self, func: Callable[..., Any]) -> dict[str, Any]:
        signature = inspect.signature(func)
        parameters = list(signature.parameters.values())
        if len(parameters) == 1:
            annotation = parameters[0].annotation
            if (
                inspect.isclass(annotation)
                and issubclass(annotation, BaseModel)
            ):
                return annotation.model_json_schema()
        properties = {}
        required = []
        for parameter in parameters:
            if parameter.default is inspect.Parameter.empty:
                required.append(parameter.name)
            properties[parameter.name] = {"type": "string"}
        return {"type": "object", "properties": properties, "required": required}

    def _tokens(self, text: str) -> list[str]:
        lowered = text.lower()
        words = re.findall(r"[a-zA-Z0-9_]+|[\u4e00-\u9fff]", lowered)
        return [word for word in words if word.strip()]

    def _run_maybe_async(self, value: Any) -> Any:
        if inspect.isawaitable(value):
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return asyncio.run(value)
            raise RuntimeError(
                "Cannot run async callback from sync API while an event loop is running; use aretrieve or provide sync callbacks."
            ) from None
        return value
