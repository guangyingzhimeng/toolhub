from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class RegistryConfig(BaseModel):
    storage_provider: str = "memory"
    namespace: str = "default"
    auto_index: bool = True


class RedisConfig(BaseModel):
    redis_url: str | None = None
    key_prefix: str = "toolhub"
    ttl_seconds: int = 86400


class VectorStoreConfig(BaseModel):
    provider: str = "memory"
    dsn: str | None = None
    collection: str = "tool_cards"
    dimension: int | None = None


class EmbeddingConfig(BaseModel):
    provider: str = "local"
    model: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    endpoint: str = "/v1/embeddings"
    timeout: float = 3.0


class KeywordIndexConfig(BaseModel):
    provider: str = "memory"
    language: str = "zh"
    min_score: float = 0.0


class BertServiceConfig(BaseModel):
    base_url: str | None = None
    api_key: str | None = None
    endpoint: str = "/v1/tool-category/predict"
    timeout: float = 1.5
    fail_open: bool = True


class RetrievalConfig(BaseModel):
    top_k: int = 10
    candidate_k: int = 30
    threshold: float = 0.0
    schema_mode: Literal["none", "summary", "full"] = "summary"


class RankingConfig(BaseModel):
    mmr_enabled: bool = True
    weights: dict[str, float] = Field(
        default_factory=lambda: {
            "vector": 0.35,
            "category": 0.25,
            "keyword": 0.15,
            "session": 0.10,
            "quality": 0.10,
            "availability": 0.05,
        }
    )
    penalties: dict[str, float] = Field(
        default_factory=lambda: {
            "failure": 0.15,
            "permission": 0.10,
            "risk": 0.10,
        }
    )


class ReflectionConfig(BaseModel):
    enabled: bool = False
    max_retries: int = 1
    trigger_events: list[str] = Field(
        default_factory=lambda: [
            "tool_not_relevant",
            "missing_parameters",
            "empty_result",
        ]
    )


class ObservabilityConfig(BaseModel):
    trace_enabled: bool = True
    metrics_sink: str = "stdout"
    log_level: str = "info"


class ToolHubConfig(BaseModel):
    registry: RegistryConfig = Field(default_factory=RegistryConfig)
    redis: RedisConfig = Field(default_factory=RedisConfig)
    vector_store: VectorStoreConfig = Field(default_factory=VectorStoreConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    keyword_index: KeywordIndexConfig = Field(default_factory=KeywordIndexConfig)
    bert_service: BertServiceConfig = Field(default_factory=BertServiceConfig)
    retrieval: RetrievalConfig = Field(default_factory=RetrievalConfig)
    ranking: RankingConfig = Field(default_factory=RankingConfig)
    reflection: ReflectionConfig = Field(default_factory=ReflectionConfig)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ToolHubConfig":
        return cls.model_validate(data)

    @classmethod
    def from_yaml(cls, path: str | Path) -> "ToolHubConfig":
        import yaml

        with Path(path).open("r", encoding="utf-8") as config_file:
            data = yaml.safe_load(config_file) or {}
        return cls.from_dict(data)

