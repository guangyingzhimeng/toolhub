import unittest

from toolhub import ToolHub, ToolHubCallbacks, ToolHubConfig
from toolhub.memory import InMemoryToolMemory


class ToolHubTests(unittest.TestCase):
    def test_register_and_retrieve_with_full_schema(self) -> None:
        hub = ToolHub()
        hub.register_tool(
            tool_id="calendar.create_event",
            name="create_event",
            description="Create calendar events and invite attendees",
            category=["calendar"],
            capabilities=["create_event"],
            aliases=["schedule meeting"],
            input_schema={
                "type": "object",
                "required": ["title"],
                "properties": {"title": {"type": "string"}},
            },
        )

        result = hub.retrieve(
            "schedule meeting",
            include_schema=True,
            schema_mode="full",
        )

        self.assertTrue(result.tools)
        self.assertEqual(result.tools[0].tool_id, "calendar.create_event")
        self.assertIsNotNone(result.tools[0].input_schema)
        self.assertEqual(result.tools[0].input_schema["required"], ["title"])

    def test_bert_callback_scores_category(self) -> None:
        def bert_classify(payload):
            self.assertEqual(payload["query"], "安排会议")
            return {"categories": [{"category": "calendar", "score": 0.9}]}

        hub = ToolHub(callbacks=ToolHubCallbacks(bert_classify=bert_classify))
        hub.register_tool(
            tool_id="calendar.create_event",
            name="create_event",
            description="Create calendar events",
            category=["calendar"],
        )

        result = hub.retrieve("安排会议")

        self.assertEqual(result.tools[0].score_breakdown["category"], 0.9)

    def test_feedback_updates_session_memory(self) -> None:
        hub = ToolHub()
        hub.register_tool(
            tool_id="calendar.create_event",
            name="create_event",
            description="Create calendar events",
            category=["calendar"],
        )

        hub.feedback(
            session_id="s_123",
            tool_id="calendar.create_event",
            event="call_success_used_in_answer",
        )
        result = hub.retrieve("anything", session_id="s_123")

        self.assertEqual(result.tools[0].tool_id, "calendar.create_event")
        self.assertGreater(result.tools[0].score_breakdown["session"], 0)

    def test_session_memory_uses_lru_lfu_quality_score(self) -> None:
        memory = InMemoryToolMemory()
        for _ in range(3):
            memory.record_feedback(
                session_id="s_123",
                tool_id="calendar.create_event",
                event="call_success_used_in_answer",
            )
        memory.record_feedback(
            session_id="s_123",
            tool_id="document.search",
            event="selected_schema_failed",
            failure_reason="wrong tool",
        )

        scores = memory.get_session_scores(
            "s_123",
            categories_by_tool={
                "calendar.create_event": ["calendar"],
                "document.search": ["document"],
            },
            active_categories=["calendar"],
        )

        self.assertGreater(scores["calendar.create_event"], scores["document.search"])

    def test_session_memory_evicts_low_score_tools(self) -> None:
        memory = InMemoryToolMemory(max_tools_per_session=2)
        memory.record_feedback(
            session_id="s_123",
            tool_id="tool.low",
            event="selected_schema_failed",
            failure_reason="bad match",
        )
        memory.record_feedback(
            session_id="s_123",
            tool_id="tool.good",
            event="call_success_used_in_answer",
        )
        memory.record_feedback(
            session_id="s_123",
            tool_id="tool.new",
            event="call_success_used_in_answer",
        )

        scores = memory.get_session_scores("s_123")

        self.assertEqual(len(scores), 2)
        self.assertNotIn("tool.low", scores)

    def test_config_from_dict(self) -> None:
        config = ToolHubConfig.from_dict(
            {
                "bert_service": {
                    "base_url": "https://bert.example.com",
                    "api_key": "secret",
                },
                "retrieval": {"top_k": 3},
            }
        )

        self.assertEqual(config.bert_service.base_url, "https://bert.example.com")
        self.assertEqual(config.retrieval.top_k, 3)


if __name__ == "__main__":
    unittest.main()
