# ToolHub 海量工具检索与上下文压缩设计方案

> **核心结论**：ToolHub 不应只做 RAG 工具搜索，而应定位为一个会话感知、分层召回、融合排序、渐进式披露的 Tool Router。MCPHub 可借鉴统一 MCP 网关、Smart Routing、工具向量索引和 Progressive Disclosure；AnyTool 可借鉴 category -> tool -> api 的分层检索，以及失败后的反思重检索闭环。

## 1. 背景与问题定义

当系统接入 100 个甚至更多工具时，如果把所有工具名称、描述和参数 schema 一次性放入上下文，会带来三个问题：

| 问题 | 影响 | ToolHub 目标 |
|---|---|---|
| 工具数量增长 | 上下文膨胀，检索噪声增加 | 只暴露 TopK 压缩工具卡片 |
| 工具描述相似 | LLM 容易选错工具 | 多路召回 + 融合排序 + 重排去重 |
| 多轮任务连续 | 每轮重新检索浪费历史信号 | Redis 维护会话级工具工作集 |
| 工具调用失败 | 一次错误选择导致任务中断 | 失败原因反馈到二次检索 |

ToolHub 的目标不是简单搜索工具，而是在每轮对话中动态选择最小、最相关、可执行的工具集合。

## 2. MCPHub 与 AnyTool 可借鉴点

### 2.1 MCPHub：统一网关与智能路由

MCPHub 的价值主要在工程架构侧：

- 将多个 MCP Server 聚合到统一入口，隐藏底层工具来源差异。
- 将工具 `name`、`description`、`parameters` 等元数据转为 embedding，使用向量索引做语义召回。
- 检索时结合可用性、权限、动态阈值等条件，避免把不可用工具交给模型。
- 采用 Progressive Disclosure：第一阶段只返回工具名、描述和摘要，模型选中后再获取完整 schema。

### 2.2 AnyTool：分层检索与反思闭环

AnyTool 的价值主要在大规模检索策略侧：

- 面对海量 API 时，不直接对所有 API 做平铺检索，而是先选 category，再选 tool，最后选 api。
- 通过层级结构减少候选空间，提高召回精度和解释性。
- 当工具选择或调用失败时，把失败原因反馈给 retriever，重新激活检索流程。
- 适合迁移为 ToolHub 的 fallback / retry 策略，避免一次 Top10 决策定死结果。

**设计启发**：MCPHub 更偏工程网关与上下文压缩，AnyTool 更偏大规模工具检索算法。ToolHub 应融合两者：网关统一管理工具，分层召回缩小候选，渐进式披露压缩上下文，失败反思保证恢复能力。

## 3. 总体设计目标

| 目标 | 说明 | 衡量指标 |
|---|---|---|
| 精准召回 | 用户意图对应工具必须进入候选集 | Recall@10、Recall@20 |
| 上下文压缩 | LLM 只看到必要工具摘要 | 平均工具上下文 token 数 |
| 低延迟 | 检索链路不能拖慢对话 | P95 检索耗时 |
| 多轮稳定 | 连续任务中保持相关工具活跃 | Session Hit Rate |
| 失败可恢复 | 工具错选后能自动修正 | Retry Success Rate |

## 4. 系统架构

```text
User Query
  -> Query Understanding
  -> BERT Category Gate
  -> Vector Recall + Keyword Recall + Session Recall
  -> Fusion Ranking
  -> Diversity Rerank / MMR
  -> Top10 Compressed Tool Cards
  -> LLM Selects Tool
  -> describe_tool 获取完整 schema
  -> call_tool
  -> Feedback 写回 Redis 与 Metrics
  -> 必要时 Reflection Retry
```

### 4.1 核心模块

| 模块 | 职责 | 关键数据 |
|---|---|---|
| Tool Registry | 管理工具元数据、类别、schema、权限、状态 | ToolCard、ToolSchema、Permission |
| Indexer | 离线构建向量索引、关键词索引、类别标签 | Embedding、BM25、BERT Label |
| Retriever | 多路召回候选工具 | vector_score、keyword_score、category_score |
| Ranker | 融合排序、权限过滤、失败惩罚、去重 | final_score、penalty、quality_score |
| Tool Memory | 维护会话级活跃工具、失败工具、工具链 | Redis Sorted Set / Hash / List |
| Tool Gateway | 执行 describe_tool 与 call_tool | Tool Schema、Execution Result |

## 5. ToolCard 数据结构

ToolCard 是检索和压缩上下文的基础。它应比原始 schema 更语义化，同时保留执行所需的关键字段。

```json
{
  "tool_id": "lark.calendar.create_event",
  "name": "create_calendar_event",
  "display_name": "创建日程",
  "description": "创建会议、邀请成员、预定会议室",
  "category": ["calendar", "schedule"],
  "capabilities": ["create_event", "invite_user", "book_room"],
  "input_schema_summary": "title, start_time, end_time, attendees, room",
  "examples": ["帮我约明天下午三点的会议"],
  "risk_level": "write",
  "permissions": ["calendar:write"],
  "status": "available"
}
```

### 5.1 上下文压缩卡片

提供给 LLM 的不应是完整 schema，而是压缩工具卡片：

```json
{
  "tool_id": "lark.calendar.create_event",
  "name": "创建日程",
  "desc": "创建会议、邀请成员、预定会议室",
  "when_to_use": "用户要安排会议或日程时使用",
  "risk_level": "write"
}
```

推荐策略：Top10 阶段不要暴露完整参数 schema。只有当模型明确选择某个工具后，再调用 `describe_tool` 获取完整 schema。这是压缩上下文最有效的策略之一。

## 6. 多路召回策略

### 6.1 BERT 类别门控

微调后的 BERT 模型适合做第一层意图分类，而不是单独承担最终排序。它负责把候选空间从 100 个工具压缩到若干大类。

- 输入：当前 query + 最近一轮意图摘要。
- 输出：Top 2-4 个类别及置信度。
- 作用：限制向量检索范围，降低噪声。
- 兜底：当分类置信度低时，允许全局向量召回。

### 6.2 向量语义召回

向量召回解决自然语言表达与工具描述不一致的问题。例如“帮我约会”可以召回日历创建工具，“查一下这个仓库问题”可以召回 GitHub 或代码搜索工具。

- 索引字段：`name`、`description`、`capabilities`、`examples`、`schema_summary`。
- 召回范围：优先在 BERT 类别内召回，低置信度时全局召回。
- 建议数量：Top 30。

### 6.3 关键词召回

关键词召回用于补足向量模型对专有名词、工具名、系统名的弱点。

- 匹配字段：`tool_id`、`name`、`display_name`、`capabilities`、`aliases`。
- 适用场景：用户明确提到“Redis”“飞书”“GitHub”“浏览器”等词。
- 建议数量：Top 20。

### 6.4 Redis 会话召回

会话召回用于保留当前任务链中的活跃工具，例如连续多轮都在处理飞书文档，则文档相关工具应获得加权。

- 从 session active tools 中取 Top 5-10。
- 只作为排序特征，不直接保送。
- 任务大类切换时快速衰减跨类工具。

## 7. 融合排序方案

初版融合评分公式：

```text
final_score =
  0.35 * vector_score
+ 0.25 * bert_category_score
+ 0.15 * keyword_score
+ 0.10 * session_affinity
+ 0.10 * tool_quality_score
+ 0.05 * availability_score
- 0.15 * failure_penalty
- 0.10 * permission_penalty
```

| 特征 | 含义 | 来源 |
|---|---|---|
| vector_score | 语义相关性 | 向量数据库 |
| bert_category_score | 类别匹配度 | BERT 分类器 |
| keyword_score | 精确词匹配 | BM25 / Token Match |
| session_affinity | 当前会话相关性 | Redis Tool Memory |
| tool_quality_score | 历史成功率和参数填充成功率 | Metrics |
| availability_score | 工具可用状态 | Tool Registry |
| failure_penalty | 近期失败惩罚 | Redis failed_tools |
| permission_penalty | 权限或风险惩罚 | Permission Check |

### 7.1 TopK 重排

- 先融合召回 Top 20-30，再重排得到 Top 10。
- 使用 MMR 做多样性控制，避免 Top10 全部来自同一类工具。
- 单工具任务提高相关性权重，复杂任务提高多样性权重。
- 高风险写工具在缺少明确意图时降权。

## 8. Redis 会话记忆设计

Redis 不建议只做简单 TTL 加减，而应维护会话级工具工作集。工具是否保留，应由最近使用、调用成功、任务链相关性、失败原因共同决定。

### 8.1 Redis Key 设计

```text
session:{id}:active_tools      Sorted Set，工具活跃分
session:{id}:failed_tools      Hash，工具最近失败原因和次数
session:{id}:intent_stack      List，最近意图摘要
session:{id}:tool_chain        List，最近工具调用链
session:{id}:banned_tools      Hash，用户明确否定的工具
```

### 8.2 更新规则

| 事件 | 建议更新 | 说明 |
|---|---|---|
| 被召回但未使用 | -0.5 | 轻微衰减，避免噪声长期占位 |
| 被选择但参数失败 | -1.0 | 可能相关，但 schema 或参数不匹配 |
| 调用成功但结果无用 | -1.5 | 说明工具选择可能错误 |
| 调用成功且答案使用结果 | +2.0 | 强正反馈 |
| 用户明确否定 | ban N turns | 短期禁止重复召回 |
| 任务大类切换 | 跨类快速衰减 | 避免旧任务污染新任务 |

风险提醒：命中 +1、未命中 -1 的线性策略容易强化误召回，也容易淘汰冷门但关键的工具。建议把成功质量、失败类型和任务切换纳入更新逻辑。

## 9. 失败反思与二次检索

借鉴 AnyTool 的反思机制，当工具调用失败时，不应立即结束任务，而应判断失败类型，并将失败原因反馈给检索器。

| 失败类型 | 处理策略 | 检索调整 |
|---|---|---|
| 工具不相关 | 降低该工具和同类工具权重 | 扩大类别范围，增强关键词召回 |
| 参数缺失 | 向用户追问或调用前置工具补参数 | 寻找信息获取类工具 |
| 权限不足 | 提示授权或切换身份 | 过滤需要该权限的工具 |
| 返回为空 | 尝试换查询条件或换工具 | 保留类别，替换具体工具 |
| 需要前置步骤 | 构建多工具链 | 召回搜索、读取、解析类工具 |

反思重检索 Query：

```text
原始用户需求
+ 当前任务意图摘要
+ 失败工具 ID
+ 失败原因
+ 排除或降权工具列表
+ 需要补充的能力
```

## 10. 对外接口设计

ToolHub 对外应暴露两类核心接口：一类用于工具提供方注册和维护工具，另一类用于 Agent / LLM Runtime 在对话中检索工具。检索接口需要能够返回已注册工具的 schema，但建议支持压缩返回和完整返回两种模式，以兼顾上下文成本和执行需要。

### 10.0 接口设计原则

- 注册侧面向工具提供方，负责写入 `ToolCard`、完整 `input_schema`、权限、类别和可用性状态。
- 检索侧面向 Agent Runtime，默认返回压缩工具卡片；当 `include_schema=true` 时返回完整 schema。
- 执行前推荐使用 `describe_tool` 单独获取目标工具完整 schema，避免每轮 Top10 都携带完整参数定义。
- 所有接口都应返回 `trace_id`，便于后续评估召回、排序、选择和调用质量。

### 10.1 工具注册接口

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

### 10.2 工具更新接口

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

### 10.3 工具状态管理接口

```json
PATCH /toolhub/tools/{tool_id}/status
{
  "status": "disabled",
  "reason": "工具维护中"
}
```

可选状态：

| 状态 | 含义 | 检索行为 |
|---|---|---|
| available | 可用 | 正常参与召回和排序 |
| degraded | 降级 | 可召回但排序降权 |
| disabled | 禁用 | 不参与召回 |
| deprecated | 废弃 | 默认不召回，可通过精确 tool_id 查询 |

### 10.4 检索接口

```json
POST /toolhub/retrieve
{
  "session_id": "s_123",
  "query": "帮我约明天下午三点和张三开会",
  "context_summary": "用户正在安排项目会议",
  "top_k": 10
}
```

响应：

```json
{
  "tools": [
    {
      "tool_id": "lark.calendar.create_event",
      "name": "创建日程",
      "desc": "创建会议、邀请成员、预定会议室",
      "when_to_use": "用户要安排会议或日程时使用",
      "score": 0.91
    }
  ],
  "trace_id": "tr_001"
}
```

### 10.5 工具检索接口：支持返回注册工具 schema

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

### 10.6 Schema 披露接口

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

### 10.7 反馈接口

```json
POST /toolhub/feedback
{
  "session_id": "s_123",
  "tool_id": "lark.calendar.create_event",
  "event": "call_success_used_in_answer",
  "failure_reason": null
}
```

## 11. 评估指标

| 指标 | 定义 | 目标 |
|---|---|---|
| Recall@10 | 正确工具是否进入 Top10 | 大于 95% |
| Precision@10 | Top10 中有效工具占比 | 大于 60% |
| Tool Selection Accuracy | LLM 最终选择工具是否正确 | 大于 85% |
| Avg Tool Context Tokens | 每轮工具上下文 token 数 | 下降 60%+ |
| Retry Success Rate | 失败后重检索成功率 | 大于 70% |
| P95 Retrieve Latency | 检索链路 P95 延迟 | 小于 300ms |

## 12. 落地路线

### Phase 1：主链路 MVP

- 定义 ToolCard 数据结构。
- 接入 BERT category gate。
- 构建向量索引和关键词索引。
- 实现融合排序 Top10。
- 输出压缩工具卡片。

### Phase 2：上下文压缩增强

- 实现 `describe_tool` 渐进式 schema 披露。
- 将完整 schema 从初始上下文中移除。
- 加入权限、可用性、风险等级过滤。

### Phase 3：会话记忆与反馈闭环

- Redis 维护 `active_tools`、`failed_tools`、`intent_stack`、`tool_chain`。
- 接入调用成功率、参数失败率、用户否定信号。
- 根据任务切换做跨类衰减。

### Phase 4：反思重检索

- 建立失败类型分类器。
- 失败时自动构造 reflection query。
- 支持排除失败工具、放宽类别、切换工具链。

## 13. 推荐技术选型

| 能力 | 推荐方案 | 说明 |
|---|---|---|
| 向量库 | pgvector / Milvus / Qdrant | 100 个工具 pgvector 足够，后续可扩展 |
| 关键词检索 | BM25 / PostgreSQL tsvector / Elasticsearch | 先用轻量方案即可 |
| 类别模型 | 微调 BERT | 作为门控，不单独决定最终结果 |
| 会话记忆 | Redis Sorted Set + Hash + List | 支持活跃分、失败原因和工具链 |
| 排序 | 规则融合 -> Learning to Rank | 先规则可解释，后续用日志训练 |
| 观测 | Trace + Metrics + Evaluation Set | 每次召回、选择、调用都要记录 |

## 14. 总结

ToolHub 的最终形态应是一个 Tool Router：离线将工具标准化为 ToolCard，在线通过 BERT 类别门控、向量召回、关键词召回和 Redis 会话召回形成候选集，再通过融合排序和重排输出 Top10 压缩工具卡片。LLM 只在选择工具后获取完整 schema，调用结果再反向更新 Redis 和质量指标。这样既能压缩上下文，又能在海量工具场景下保持稳定、精准、可恢复的工具检索能力。
