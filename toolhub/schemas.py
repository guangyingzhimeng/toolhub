from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


class ToolStatus(str, Enum):
    AVAILABLE = "available"
    DEGRADED = "degraded"
    DISABLED = "disabled"
    DEPRECATED = "deprecated"


class ToolEndpoint(BaseModel):
    type: str = "local"
    server: str | None = None
    method: str | None = None
    url: str | None = None


class ToolCard(BaseModel):
    tool_id: str
    name: str
    description: str
    display_name: str | None = None
    category: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    input_schema_summary: str | None = None
    endpoint: ToolEndpoint | dict[str, Any] | None = None
    risk_level: Literal["read", "write", "high-risk-write"] = "read"
    permissions: list[str] = Field(default_factory=list)
    status: ToolStatus = ToolStatus.AVAILABLE
    version: int = 1
    quality_score: float = 0.0

    def searchable_text(self) -> str:
        parts = [
            self.tool_id,
            self.name,
            self.display_name or "",
            self.description,
            " ".join(self.category),
            " ".join(self.capabilities),
            " ".join(self.aliases),
            " ".join(self.examples),
            self.input_schema_summary or "",
        ]
        return " ".join(part for part in parts if part).lower()

    def compact_dict(self, schema_mode: Literal["none", "summary", "full"] = "none") -> dict[str, Any]:
        data: dict[str, Any] = {
            "tool_id": self.tool_id,
            "name": self.name,
            "display_name": self.display_name or self.name,
            "description": self.description,
            "category": self.category,
            "capabilities": self.capabilities,
            "risk_level": self.risk_level,
            "permissions": self.permissions,
            "status": self.status.value,
            "version": self.version,
        }
        if schema_mode == "summary":
            data["input_schema_summary"] = self.input_schema_summary
            data["required"] = self.input_schema.get("required", [])
        elif schema_mode == "full":
            data["input_schema"] = self.input_schema
            data["output_schema"] = self.output_schema
        return data


class RetrievedTool(BaseModel):
    tool_id: str
    name: str
    display_name: str
    description: str
    category: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    risk_level: str = "read"
    permissions: list[str] = Field(default_factory=list)
    status: str = ToolStatus.AVAILABLE.value
    version: int = 1
    score: float = 0.0
    score_breakdown: dict[str, float] = Field(default_factory=dict)
    input_schema_summary: str | None = None
    required: list[str] = Field(default_factory=list)
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None


class RetrieveResult(BaseModel):
    tools: list[RetrievedTool]
    trace_id: str

