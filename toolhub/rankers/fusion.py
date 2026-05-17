from __future__ import annotations

from typing import Any

from ..config import ToolHubConfig
from ..schemas import ToolCard, ToolStatus


class FusionRanker:
    def __init__(
        self,
        *,
        weights: dict[str, float] | None = None,
        penalties: dict[str, float] | None = None,
    ) -> None:
        self.weights = weights or ToolHubConfig().ranking.weights
        self.penalties = penalties or ToolHubConfig().ranking.penalties

    @classmethod
    def from_config(cls, config: ToolHubConfig) -> "FusionRanker":
        return cls(weights=config.ranking.weights, penalties=config.ranking.penalties)

    def rank(
        self,
        candidates: list[dict[str, Any]],
        *,
        top_k: int,
    ) -> list[dict[str, Any]]:
        scored: list[dict[str, Any]] = []
        for candidate in candidates:
            tool: ToolCard = candidate["tool"]
            breakdown = {
                "vector": float(candidate.get("vector_score", 0.0)),
                "category": float(candidate.get("category_score", 0.0)),
                "keyword": float(candidate.get("keyword_score", 0.0)),
                "session": float(candidate.get("session_score", 0.0)),
                "quality": float(tool.quality_score),
                "availability": self._availability_score(tool),
            }
            score = sum(
                self.weights.get(name, 0.0) * value for name, value in breakdown.items()
            )
            score -= self.penalties.get("failure", 0.0) * float(
                candidate.get("failure_penalty", 0.0)
            )
            score -= self.penalties.get("risk", 0.0) * self._risk_penalty(tool)
            candidate = dict(candidate)
            candidate["score"] = score
            candidate["score_breakdown"] = breakdown
            scored.append(candidate)
        return sorted(scored, key=lambda item: item["score"], reverse=True)[:top_k]

    def _availability_score(self, tool: ToolCard) -> float:
        if tool.status == ToolStatus.AVAILABLE:
            return 1.0
        if tool.status == ToolStatus.DEGRADED:
            return 0.5
        return 0.0

    def _risk_penalty(self, tool: ToolCard) -> float:
        if tool.risk_level == "high-risk-write":
            return 1.0
        if tool.risk_level == "write":
            return 0.3
        return 0.0

