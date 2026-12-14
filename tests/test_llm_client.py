"""Unit tests for the bounded LLM client (change harden-batch-pipeline, tasks 1.1-1.3)."""

import unittest
from unittest import mock

from voice_knowledge_lab.llm_client import LlamaServerClient


def fake_response(message: dict):
    resp = mock.MagicMock()
    resp.json.return_value = {"choices": [{"message": message}]}
    return resp


def run_chat(user_prompt: str, response_message: dict, **client_kwargs):
    """Run one chat() call against a mocked httpx.Client; return (post_call_args, result)."""
    client = LlamaServerClient(base_url="http://x/v1", api_key="k", **client_kwargs)
    with mock.patch("httpx.Client") as MockClient:
        http_client = MockClient.return_value.__enter__.return_value
        http_client.post.return_value = fake_response(response_message)
        result = client.chat("cleaner", "test-model", "sys", user_prompt)
        post_args, post_kwargs = http_client.post.call_args
    return post_kwargs, result, MockClient


class TestMaxTokensBudget(unittest.TestCase):
    """Task 1.1: integer max_tokens, scaled estimate with a hard cap."""

    def test_small_input_gets_scaled_estimate(self):
        # 300 chars // 3 = 100 tokens -> int(100 * 1.3) = 130
        kwargs, _, _ = run_chat("a" * 300, {"content": "ok"})
        value = kwargs["json"]["max_tokens"]
        self.assertIsInstance(value, int)
        self.assertEqual(value, 130)

    def test_huge_input_is_capped(self):
        kwargs, _, _ = run_chat("a" * 300_000, {"content": "ok"}, max_tokens_cap=4096)
        value = kwargs["json"]["max_tokens"]
        self.assertIsInstance(value, int)
        self.assertEqual(value, 4096)

    def test_default_cap_is_4096(self):
        client = LlamaServerClient(base_url="http://x/v1", api_key="k")
        self.assertEqual(client.max_tokens_cap, 4096)


class TestThinkingControl(unittest.TestCase):
    """Task 1.2: enable_thinking in the request + reasoning-content verification."""

    def test_thinking_disabled_by_default(self):
        kwargs, result, _ = run_chat("hello", {"content": "ok"})
        self.assertEqual(kwargs["json"]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertFalse(result.metadata["enable_thinking"])
        self.assertNotIn("reasoning_content_unexpected", result.metadata)

    def test_thinking_enabled_passthrough(self):
        kwargs, _, _ = run_chat("hello", {"content": "ok"}, enable_thinking=True)
        self.assertEqual(kwargs["json"]["chat_template_kwargs"], {"enable_thinking": True})

    def test_unexpected_reasoning_content_flagged_and_excluded(self):
        kwargs, result, _ = run_chat(
            "hello",
            {"content": "final answer", "reasoning_content": "hmm let me think..."},
        )
        self.assertTrue(result.metadata["reasoning_content_unexpected"])
        self.assertEqual(result.content, "final answer")

    def test_reasoning_expected_when_thinking_enabled(self):
        _, result, _ = run_chat(
            "hello",
            {"content": "final answer", "reasoning_content": "hmm"},
            enable_thinking=True,
        )
        self.assertNotIn("reasoning_content_unexpected", result.metadata)


class TestTimeouts(unittest.TestCase):
    """Task 1.3: timeout reaches the httpx client; per-step override via pipeline config."""

    def test_timeout_reaches_httpx_client(self):
        client = LlamaServerClient(base_url="http://x/v1", api_key="k", timeout_seconds=42.0)
        with mock.patch("httpx.Client") as MockClient:
            MockClient.return_value.__enter__.return_value.post.return_value = fake_response(
                {"content": "ok"}
            )
            client.chat("cleaner", "m", "s", "u")
        MockClient.assert_called_once_with(timeout=42.0)

    def test_default_timeout_is_600(self):
        client = LlamaServerClient(base_url="http://x/v1", api_key="k")
        self.assertEqual(client.timeout_seconds, 600.0)

    def test_pipeline_step_override_reaches_client(self):
        from voice_knowledge_lab.pipeline import _build_client

        llm_cfg = {"default_base_url": "http://x/v1", "timeout_seconds": 600.0}
        step_cfg = {"timeout_seconds": 42.0}
        client = _build_client(llm_cfg, step_cfg)
        self.assertEqual(client.timeout_seconds, 42.0)

    def test_pipeline_default_timeout_is_600(self):
        from voice_knowledge_lab.pipeline import _build_client

        client = _build_client({"default_base_url": "http://x/v1"}, {})
        self.assertEqual(client.timeout_seconds, 600.0)


if __name__ == "__main__":
    unittest.main()
