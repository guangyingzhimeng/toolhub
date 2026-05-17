from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from toolhub import ToolHub


def main() -> None:
    hub = ToolHub()
    hub.register_tool(
        tool_id="lark.calendar.create_event",
        name="create_calendar_event",
        display_name="创建日程",
        description="创建会议、邀请成员、预定会议室",
        category=["calendar", "schedule"],
        capabilities=["create_event", "invite_user", "book_room"],
        aliases=["约会议", "创建会议", "安排日程"],
        examples=["帮我约明天下午三点和张三开会"],
        input_schema={
            "type": "object",
            "required": ["title", "start_time", "end_time"],
            "properties": {
                "title": {"type": "string", "description": "日程标题"},
                "start_time": {"type": "string", "description": "开始时间"},
                "end_time": {"type": "string", "description": "结束时间"},
            },
        },
        risk_level="write",
    )

    result = hub.retrieve(
        "帮我约明天下午三点和张三开会",
        session_id="s_123",
        top_k=5,
        include_schema=True,
        schema_mode="full",
    )

    print(result.tools[0].tool_id)
    print(result.tools[0].input_schema["required"])


if __name__ == "__main__":
    main()
