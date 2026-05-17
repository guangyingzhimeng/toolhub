from __future__ import annotations

from typing import Any

from ..config import BertServiceConfig, ToolHubConfig


class HttpBertCategoryGate:
    def __init__(
        self,
        *,
        base_url: str | None,
        api_key: str | None = None,
        endpoint: str = "/v1/tool-category/predict",
        timeout: float = 1.5,
        fail_open: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/") if base_url else None
        self.api_key = api_key
        self.endpoint = endpoint
        self.timeout = timeout
        self.fail_open = fail_open

    @classmethod
    def from_config(cls, config: ToolHubConfig) -> "HttpBertCategoryGate":
        service: BertServiceConfig = config.bert_service
        return cls(
            base_url=service.base_url,
            api_key=service.api_key,
            endpoint=service.endpoint,
            timeout=service.timeout,
            fail_open=service.fail_open,
        )

    def classify(
        self,
        *,
        query: str,
        context_summary: str | None = None,
        session_id: str | None = None,
        candidate_categories: list[str] | None = None,
        top_k: int = 4,
        threshold: float = 0.35,
    ) -> dict[str, Any]:
        if not self.base_url:
            return {"categories": [], "confidence": 0.0, "fail_open": self.fail_open}

        try:
            import httpx
        except ImportError:
            if self.fail_open:
                return {
                    "categories": [],
                    "confidence": 0.0,
                    "error": "httpx is not installed",
                    "fail_open": True,
                }
            raise

        payload = {
            "query": query,
            "context_summary": context_summary,
            "session_id": session_id,
            "candidate_categories": candidate_categories or [],
            "top_k": top_k,
            "threshold": threshold,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            response = httpx.post(
                f"{self.base_url}{self.endpoint}",
                json=payload,
                headers=headers,
                timeout=self.timeout,
            )
            response.raise_for_status()
            return response.json()
        except Exception as exc:
            if self.fail_open:
                return {
                    "categories": [],
                    "confidence": 0.0,
                    "error": str(exc),
                    "fail_open": True,
                }
            raise

