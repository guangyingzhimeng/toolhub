# ToolHub SDK

SDK-first tool registry, retrieval, and schema routing for LLM agents.

```bash
pip install toolhub-sdk
```

```python
from toolhub import ToolHub

hub = ToolHub()
hub.register_tool(
    tool_id="calendar.create_event",
    name="create_event",
    description="Create calendar events and invite attendees",
    category=["calendar"],
    input_schema={"type": "object", "properties": {"title": {"type": "string"}}},
)

result = hub.retrieve("schedule a meeting", include_schema=True, schema_mode="full")
print(result.tools[0].tool_id)
```

