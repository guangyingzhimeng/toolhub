# 17. SDK First 适配设计：Python 包交付

ToolHub 推荐以 Python SDK 方式交付，而不是默认提供 HTTP 服务。业务方通过 `pip install` 安装 SDK，在自己的 Agent Runtime、MCP Server、FastAPI 服务或离线任务中直接初始化 ToolHub、注册工具、检索工具和获取 schema。

## 17.1 交付形态调整

原先文档中的 `/toolhub/tools/register`、`/toolhub/retrieve`、`/toolhub/describe_tool` 等 HTTP 接口，调整为 SDK 方法。HTTP 服务不作为核心交付形态，只保留为可选 adapter。

| 能力 | HTTP 形态 | SDK First 形态 |
|---|---|---|
| 工具注册 | `POST /toolhub/tools/register` | `hub.register_tool(...)` / `@hub.tool(...)` |
| 工具检索 | `POST /toolhub/retrieve` | `hub.retrieve(...)` |
| 获取 schema | `POST /toolhub/describe_tool` | `hub.describe_tool(tool_id)` |
| 调用反馈 | `POST /toolhub/feedback` | `hub.feedback(...)` |
| 工具状态管理 | `PATCH /toolhub/tools/{tool_id}/status` | `hub.set_tool_status(...)` |
| HTTP 服务 | 默认服务 | 可选 `toolhub.adapters.fastapi` |

## 17.2 安装方式

发布到 PyPI 后，用户可通过 pip 安装：

```bash
pip install toolhub-sdk
```

如果项目最终包名确定为 `toolhub`，则安装命令可调整为：

```bash
pip install toolhub
```

建议包名优先考虑 `toolhub-sdk`，避免与已有同名项目或通用名称冲突。

## 17.3 推荐包结构

```text
toolhub/
  __init__.py
  hub.py
  schemas.py
  registry.py
  retrievers/
    vector.py
    keyword.py
    bert.py
    session.py
  rankers/
    fusion.py
    mmr.py
  memory/
    redis.py
    in_memory.py
  indexes/
    pgvector.py
    qdrant.py
    bm25.py
  adapters/
    mcp.py
    fastapi.py
  telemetry/
    metrics.py
    tracing.py
```

## 17.4 SDK 初始化

```python
from toolhub import ToolHub
from toolhub.memory import RedisToolMemory
from toolhub.indexes import PgVectorIndex, BM25Index
from toolhub.retrievers import BertCategoryGate
from toolhub.rankers import FusionRanker

hub = ToolHub(
    vector_index=PgVectorIndex(dsn="postgresql://user:pass@localhost:5432/toolhub"),
    keyword_index=BM25Index(),
    category_gate=BertCategoryGate(model_path="./models/toolhub-bert"),
    memory=RedisToolMemory(url="redis://localhost:6379/0"),
    ranker=FusionRanker(),
)
```

SDK 初始化时应允许替换组件，避免把用户锁死在某个向量库、Redis、BERT 框架或排序器上。

## 17.5 工具注册 API

### 17.5.1 显式注册

```python
from toolhub import ToolSchema, ToolEndpoint

hub.register_tool(
    tool_id="lark.calendar.create_event",
    name="create_calendar_event",
    display_name="创建日程",
    description="创建会议、邀请成员、预定会议室",
    category=["calendar", "schedule"],
    capabilities=["create_event", "invite_user", "book_room"],
    aliases=["约会议", "创建会议", "安排日程"],
    examples=[
        "帮我约明天下午三点和张三开会",
        "安排一个项目评审会议",
    ],
    input_schema={
        "type": "object",
        "required": ["title", "start_time", "end_time"],
        "properties": {
            "title": {"type": "string", "description": "日程标题"},
            "start_time": {"type": "string", "description": "开始时间，ISO 8601 格式"},
            "end_time": {"type": "string", "description": "结束时间，ISO 8601 格式"},
        },
    },
    output_schema={
        "type": "object",
        "properties": {
            "event_id": {"type": "string"},
            "event_url": {"type": "string"},
        },
    },
    endpoint=ToolEndpoint(
        type="mcp",
        server="lark-calendar",
        method="calendar.create_event",
    ),
    risk_level="write",
    permissions=["calendar:write"],
)
```

### 17.5.2 装饰器注册

```python
from pydantic import BaseModel, Field
from toolhub import ToolHub

hub = ToolHub()

class CreateEventInput(BaseModel):
    title: str = Field(description="日程标题")
    start_time: str = Field(description="开始时间，ISO 8601 格式")
    end_time: str = Field(description="结束时间，ISO 8601 格式")

@hub.tool(
    tool_id="lark.calendar.create_event",
    display_name="创建日程",
    description="创建会议、邀请成员、预定会议室",
    category=["calendar", "schedule"],
    capabilities=["create_event", "invite_user"],
    risk_level="write",
)
def create_calendar_event(args: CreateEventInput) -> dict:
    return {
        "event_id": "evt_123",
        "event_url": "https://example.com/events/evt_123",
    }
```

装饰器模式适合 Python 本地函数工具。显式注册模式适合 MCP、远程工具、CLI 工具和第三方 API。

## 17.6 工具检索 API：返回已注册工具 schema

```python
result = hub.retrieve(
    query="帮我约明天下午三点和张三开会",
    session_id="s_123",
    context_summary="用户正在安排项目会议",
    top_k=10,
    include_schema=True,
    schema_mode="full",
    filters={
        "risk_levels": ["read", "write"],
        "status": ["available", "degraded"],
        "categories": ["calendar", "contact"],
    },
)

for tool in result.tools:
    print(tool.tool_id)
    print(tool.score)
    print(tool.input_schema)
```

`schema_mode` 仍建议保留三种模式：

| schema_mode | SDK 返回内容 | 使用场景 |
|---|---|---|
| `none` | 只返回压缩工具卡片 | 默认模式，最大化上下文压缩 |
| `summary` | 返回 required 参数和 schema 摘要 | 工具选择阶段 |
| `full` | 返回完整 `input_schema` / `output_schema` | Runtime 准备直接绑定工具 |

返回对象建议结构：

```python
RetrieveResult(
    tools=[
        RetrievedTool(
            tool_id="lark.calendar.create_event",
            name="create_calendar_event",
            display_name="创建日程",
            description="创建会议、邀请成员、预定会议室",
            score=0.91,
            score_breakdown={
                "vector": 0.86,
                "category": 0.94,
                "keyword": 0.72,
                "session": 0.30,
            },
            input_schema={...},
            output_schema={...},
        )
    ],
    trace_id="tr_003",
)
```

## 17.7 获取单个工具 schema

```python
schema = hub.describe_tool("lark.calendar.create_event")

print(schema.input_schema)
print(schema.output_schema)
print(schema.version)
```

推荐默认链路仍然是：先 `retrieve(..., schema_mode="none" 或 "summary")`，模型选中工具后，再 `describe_tool(tool_id)` 获取完整 schema。只有在 Agent Runtime 必须一次性绑定工具时，才使用 `include_schema=True, schema_mode="full"`。

## 17.8 反馈 API

```python
hub.feedback(
    session_id="s_123",
    tool_id="lark.calendar.create_event",
    event="call_success_used_in_answer",
    failure_reason=None,
    trace_id="tr_003",
)
```

常见事件：

| event | 含义 | 记忆更新 |
|---|---|---|
| `retrieved_not_used` | 被召回但未使用 | 轻微衰减 |
| `selected_schema_failed` | 被选择但参数构造失败 | 中等惩罚 |
| `call_success_unused` | 调用成功但答案未使用 | 降权 |
| `call_success_used_in_answer` | 调用成功且结果被答案使用 | 强正反馈 |
| `user_rejected_tool` | 用户明确否定该工具 | 短期 ban |

## 17.9 可选 HTTP Adapter

虽然核心交付是 SDK，但可以提供可选 HTTP adapter，方便非 Python 系统接入。

```python
from toolhub import ToolHub
from toolhub.adapters.fastapi import create_app

hub = ToolHub(...)
app = create_app(hub)
```

启动后可暴露与原文档兼容的接口：

```text
POST /toolhub/tools/register
POST /toolhub/retrieve
POST /toolhub/describe_tool
POST /toolhub/feedback
```

这样设计可以兼顾两类用户：Python Agent 直接用 SDK，非 Python 系统通过 adapter 调用 HTTP。

## 17.10 PyPI 发布配置

`pyproject.toml` 示例：

```toml
[project]
name = "toolhub-sdk"
version = "0.1.0"
description = "SDK-first tool registry, retrieval, and schema routing for LLM agents."
readme = "README.md"
requires-python = ">=3.9"
dependencies = [
  "pydantic>=2.0",
  "numpy>=1.24",
  "redis>=5.0",
]

[project.optional-dependencies]
pgvector = ["psycopg[binary]>=3.1"]
qdrant = ["qdrant-client>=1.7"]
bert = ["torch>=2.0", "transformers>=4.40"]
fastapi = ["fastapi>=0.110", "uvicorn>=0.29"]
all = [
  "psycopg[binary]>=3.1",
  "qdrant-client>=1.7",
  "torch>=2.0",
  "transformers>=4.40",
  "fastapi>=0.110",
  "uvicorn>=0.29",
]

[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"
```

推荐安装方式：

```bash
pip install toolhub-sdk
pip install "toolhub-sdk[pgvector,bert,fastapi]"
```

## 17.11 SDK First 后的架构变化

```text
Application / Agent Runtime
  -> import toolhub
  -> register tools
  -> retrieve tools
  -> get schemas
  -> call selected tools
  -> feedback to ToolHub memory

ToolHub SDK
  -> Registry
  -> Indexer
  -> Retriever
  -> Ranker
  -> Memory
  -> Optional Adapters
```

SDK 模式下，ToolHub 不是中心化服务，而是嵌入到 Agent Runtime 内部的工具路由组件。这样减少一次网络跳转，也更容易与本地函数、MCP Client、企业内部 SDK 和 Agent 框架集成。

## 17.12 文档中 HTTP 章节的解释

第 16 章中的 HTTP 接口可保留为“协议等价定义”，但实现优先级应调整为：

1. Python SDK 核心能力。
2. 本地函数和 MCP 工具注册。
3. SDK 检索返回 schema。
4. 可选 FastAPI adapter 暴露 HTTP。

因此，后续实现时应先完成 `ToolHub` Python 类和核心数据模型，再考虑 HTTP adapter。
