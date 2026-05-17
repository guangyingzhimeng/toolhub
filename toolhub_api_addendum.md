# 16. 对外接口补充设计：工具注册与工具检索

ToolHub 对外应暴露两类核心接口：一类用于工具提供方注册和维护工具，另一类用于 Agent / LLM Runtime 在对话中检索工具。检索接口需要能够返回已注册工具的 schema，但建议支持压缩返回和完整返回两种模式，以兼顾上下文成本和执行需要。

## 16.1 接口设计原则

- 注册侧面向工具提供方，负责写入 `ToolCard`、完整 `input_schema`、权限、类别和可用性状态。
- 检索侧面向 Agent Runtime，默认返回压缩工具卡片；当 `include_schema=true` 时返回完整 schema。
- 执行前推荐使用 `describe_tool` 单独获取目标工具完整 schema，避免每轮 Top10 都携带完整参数定义。
- 所有接口都应返回 `trace_id`，便于后续评估召回、排序、选择和调用质量。

## 16.2 工具注册接口

```json
POST /toolhub/tools/register
{
  "tool_id": "lark.calendar.create_event",
  "name": "create_calendar_event",
  "display_name": "创建日程",
  "description": "创建会议、邀请成员、预定会议室",
  "category": ["calendar", "schedule"],
  "capabilities": ["create_event", "invite_user", "book_room"],
  "aliases": ["约会议", "创建会议", "安排日程"],
  "examples": [
    "帮我约明天下午三点和张三开会",
    "安排一个项目评审会议"
  ],
  "input_schema": {
    "type": "object",
    "required": ["title", "start_time", "end_time"],
    "properties": {
      "title": {
        "type": "string",
        "description": "日程标题"
      },
      "start_time": {
        "type": "string",
        "description": "开始时间，ISO 8601 格式"
      },
      "end_time": {
        "type": "string",
        "description": "结束时间，ISO 8601 格式"
      },
      "attendees": {
        "type": "array",
        "items": { "type": "string" },
        "description": "参会人 open_id 或邮箱"
      }
    }
  },
  "output_schema": {
    "type": "object",
    "properties": {
      "event_id": { "type": "string" },
      "event_url": { "type": "string" }
    }
  },
  "risk_level": "write",
  "permissions": ["calendar:write"],
  "endpoint": {
    "type": "mcp",
    "server": "lark-calendar",
    "method": "calendar.create_event"
  },
  "status": "available"
}
```

响应：

```json
{
  "tool_id": "lark.calendar.create_event",
  "version": 1,
  "status": "registered",
  "indexed": true,
  "trace_id": "tr_001"
}
```

注册成功后，ToolHub 需要异步或同步完成以下处理：

- 生成 `input_schema_summary`。
- 生成 embedding 并写入向量索引。
- 写入关键词索引。
- 写入类别索引。
- 初始化工具质量指标。

## 16.3 工具更新接口

```json
PUT /toolhub/tools/{tool_id}
{
  "description": "创建会议、邀请成员、预定会议室，并支持设置提醒",
  "capabilities": ["create_event", "invite_user", "book_room", "set_reminder"],
  "input_schema": {
    "type": "object",
    "required": ["title", "start_time", "end_time"],
    "properties": {
      "title": { "type": "string" },
      "start_time": { "type": "string" },
      "end_time": { "type": "string" },
      "reminder_minutes": { "type": "integer" }
    }
  },
  "status": "available"
}
```

响应：

```json
{
  "tool_id": "lark.calendar.create_event",
  "version": 2,
  "status": "updated",
  "reindexed": true,
  "trace_id": "tr_002"
}
```

## 16.4 工具状态管理接口

```json
PATCH /toolhub/tools/{tool_id}/status
{
  "status": "disabled",
  "reason": "工具维护中"
}
```

| 状态 | 含义 | 检索行为 |
|---|---|---|
| available | 可用 | 正常参与召回和排序 |
| degraded | 降级 | 可召回但排序降权 |
| disabled | 禁用 | 不参与召回 |
| deprecated | 废弃 | 默认不召回，可通过精确 tool_id 查询 |

## 16.5 工具检索接口：支持返回注册工具 schema

为了满足 Agent Runtime 在一次请求中直接获得可调用工具 schema 的需求，`/toolhub/retrieve` 应支持 `include_schema` 参数。

```json
POST /toolhub/retrieve
{
  "session_id": "s_123",
  "query": "帮我约明天下午三点和张三开会",
  "context_summary": "用户正在安排项目会议",
  "top_k": 10,
  "include_schema": true,
  "schema_mode": "full",
  "filters": {
    "risk_levels": ["read", "write"],
    "status": ["available", "degraded"],
    "categories": ["calendar", "contact"]
  }
}
```

响应：

```json
{
  "tools": [
    {
      "tool_id": "lark.calendar.create_event",
      "name": "create_calendar_event",
      "display_name": "创建日程",
      "description": "创建会议、邀请成员、预定会议室",
      "category": ["calendar", "schedule"],
      "capabilities": ["create_event", "invite_user", "book_room"],
      "risk_level": "write",
      "permissions": ["calendar:write"],
      "score": 0.91,
      "input_schema": {
        "type": "object",
        "required": ["title", "start_time", "end_time"],
        "properties": {
          "title": {
            "type": "string",
            "description": "日程标题"
          },
          "start_time": {
            "type": "string",
            "description": "开始时间，ISO 8601 格式"
          },
          "end_time": {
            "type": "string",
            "description": "结束时间，ISO 8601 格式"
          }
        }
      }
    }
  ],
  "trace_id": "tr_003"
}
```

`schema_mode` 建议支持三种模式：

| schema_mode | 返回内容 | 使用场景 |
|---|---|---|
| none | 不返回 schema，只返回压缩工具卡片 | 默认模式，最省上下文 |
| summary | 返回 `input_schema_summary` 和 required 参数 | 工具选择阶段 |
| full | 返回完整 `input_schema` / `output_schema` | Agent Runtime 准备直接调用工具 |

## 16.6 Schema 披露接口

```json
POST /toolhub/describe_tool
{
  "tool_id": "lark.calendar.create_event"
}
```

响应：

```json
{
  "tool_id": "lark.calendar.create_event",
  "version": 2,
  "input_schema": {
    "type": "object",
    "required": ["title", "start_time", "end_time"],
    "properties": {
      "title": { "type": "string" },
      "start_time": { "type": "string" },
      "end_time": { "type": "string" }
    }
  },
  "output_schema": {
    "type": "object",
    "properties": {
      "event_id": { "type": "string" },
      "event_url": { "type": "string" }
    }
  },
  "trace_id": "tr_004"
}
```

## 16.7 推荐返回策略

| 场景 | 推荐接口 | schema_mode | 原因 |
|---|---|---|---|
| 普通对话检索 | `/toolhub/retrieve` | none | 最大化上下文压缩 |
| 工具选择阶段 | `/toolhub/retrieve` | summary | 让模型知道必要参数但不暴露完整 schema |
| 运行时直接绑定工具 | `/toolhub/retrieve` | full | 返回注册工具 schema，Agent 可直接调用 |
| 已确定工具 | `/toolhub/describe_tool` | full | 精确获取单个工具完整 schema |

## 16.8 注册与检索的工程约束

- `tool_id` 必须全局唯一，建议使用 `{domain}.{resource}.{action}` 命名。
- 每次 schema 变化都应递增 `version`，并触发重新索引。
- 检索返回中应包含 `score`、`rank_reason` 或 `score_breakdown`，方便调试召回质量。
- 禁用、废弃、权限不足的工具默认不返回，除非请求显式开启 debug 模式。
- 对写操作和高风险工具，应在 ToolCard 中标记 `risk_level`，并在排序阶段做风险降权。
