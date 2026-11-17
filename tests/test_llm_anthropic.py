"""Anthropic adapter: serialization, parsing, error classification (mocked SDK)."""
import json
import types
import unittest

import anthropic
import httpx2

from jarvis.llm.base import ProviderError
from jarvis.llm.providers.anthropic import AnthropicProvider


def fake_text_block(text):
    return types.SimpleNamespace(type="text", text=text)


def fake_tool_use(id_, name, input_dict):
    return types.SimpleNamespace(type="tool_use", id=id_, name=name, input=input_dict)


def fake_message(content, stop_reason="end_turn", usage=None, model="claude-test-1"):
    return types.SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        usage=usage,
        model=model,
    )


def fake_usage(input_tokens=10, output_tokens=5):
    return types.SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens)


def make_provider(**overrides):
    kwargs = {"api_key": "test-key", "model": "claude-test-1"}
    kwargs.update(overrides)
    return AnthropicProvider(**kwargs)


class CapturingClient:
    """Fake anthropic client that records create() kwargs and returns a canned response."""

    def __init__(self, response=None, error=None):
        self.kwargs = None
        self._response = response
        self._error = error
        self.messages = types.SimpleNamespace(create=self._create)

    def _create(self, **kwargs):
        self.kwargs = kwargs
        if self._error is not None:
            raise self._error
        return self._response


class SerializationTest:
    """Canonical (OpenAI-style) messages -> Anthropic Messages API format."""

    def test_system_message_moves_to_top_level_param(self):
        msgs = [
            {"role": "system", "content": "You are J.A.R.V.I.S."},
            {"role": "user", "content": "hello"},
        ]
        out = make_provider().serialize_messages(msgs)
        self.assertEqual(out["system"], "You are J.A.R.V.I.S.")
        self.assertEqual([m["role"] for m in out["messages"]], ["user"])

    def test_multiple_system_messages_joined(self):
        msgs = [
            {"role": "system", "content": "part one"},
            {"role": "system", "content": "part two"},
            {"role": "user", "content": "hi"},
        ]
        out = make_provider().serialize_messages(msgs)
        self.assertEqual(out["system"], "part one\n\npart two")

    def test_user_message_maps_to_user_role(self):
        out = make_provider().serialize_messages([{"role": "user", "content": "hello"}])
        self.assertEqual(out["messages"][0]["role"], "user")
        self.assertEqual(out["messages"][0]["content"], [{"type": "text", "text": "hello"}])

    def test_assistant_tool_calls_become_tool_use_blocks(self):
        msgs = [
            {"role": "user", "content": "open steam"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": "open_application",
                            "arguments": '{"app_name": "steam"}',
                        },
                    }
                ],
            },
        ]
        out = make_provider().serialize_messages(msgs)
        asst = out["messages"][1]
        self.assertEqual(asst["role"], "assistant")
        block = asst["content"][0]
        self.assertEqual(block["type"], "tool_use")
        self.assertEqual(block["id"], "call_1")
        self.assertEqual(block["name"], "open_application")
        self.assertEqual(block["input"], {"app_name": "steam"})

    def test_assistant_text_kept_as_text_block_alongside_tool_use(self):
        msgs = [
            {
                "role": "assistant",
                "content": "On it, Master.",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "t", "arguments": "{}"},
                    }
                ],
            }
        ]
        out = make_provider().serialize_messages(msgs)
        kinds = [b["type"] for b in out["messages"][0]["content"]]
        self.assertEqual(kinds, ["text", "tool_use"])

    def test_tool_result_becomes_tool_result_block_in_user_message(self):
        msgs = [
            {"role": "tool", "tool_call_id": "call_9", "content": "Steam is open, Master."}
        ]
        out = make_provider().serialize_messages(msgs)
        self.assertEqual(out["messages"][0]["role"], "user")
        block = out["messages"][0]["content"][0]
        self.assertEqual(block["type"], "tool_result")
        self.assertEqual(block["tool_use_id"], "call_9")
        self.assertEqual(block["content"], "Steam is open, Master.")

    def test_consecutive_tool_results_merge_into_one_user_message(self):
        msgs = [
            {"role": "tool", "tool_call_id": "call_1", "content": "result one"},
            {"role": "tool", "tool_call_id": "call_2", "content": "result two"},
        ]
        out = make_provider().serialize_messages(msgs)
        self.assertEqual(len(out["messages"]), 1)
        self.assertEqual(out["messages"][0]["role"], "user")
        kinds = [b["type"] for b in out["messages"][0]["content"]]
        self.assertEqual(kinds, ["tool_result", "tool_result"])

    def test_tool_results_then_user_reply_stay_alternating(self):
        msgs = [
            {"role": "tool", "tool_call_id": "call_1", "content": "result"},
            {"role": "user", "content": "and now this"},
        ]
        out = make_provider().serialize_messages(msgs)
        roles = [m["role"] for m in out["messages"]]
        self.assertEqual(roles, ["user"])
        texts = [b.get("text") for b in out["messages"][0]["content"] if b["type"] == "text"]
        self.assertEqual(texts, ["and now this"])

    def test_openai_tool_schema_translated_to_input_schema(self):
        tools = [
            {
                "type": "function",
                "function": {
                    "name": "open_application",
                    "description": "Open an app",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ]
        out = make_provider().serialize_tools(tools)
        self.assertEqual(out[0]["name"], "open_application")
        self.assertEqual(out[0]["description"], "Open an app")
        self.assertEqual(out[0]["input_schema"], {"type": "object", "properties": {}})
        self.assertNotIn("parameters", out[0])


class RequestBuildingTest:
    """complete() request shape against a capturing fake client."""

    def test_sends_model_system_messages_max_tokens(self):
        client = CapturingClient(
            response=fake_message([fake_text_block("Done, Master.")], usage=fake_usage())
        )
        provider = make_provider(client=client)
        provider.complete(
            [{"role": "system", "content": "sys"}, {"role": "user", "content": "hi"}],
            tools=None,
        )
        kwargs = client.kwargs
        self.assertEqual(kwargs["model"], "claude-test-1")
        self.assertEqual(kwargs["system"], "sys")
        self.assertEqual(kwargs["max_tokens"], 500)  # REQUIRED by Messages API

    def test_temperature_travels_via_extra_body_not_signature(self):
        # anthropic 2.x removed temperature from create(); it must be merged
        # into the JSON body through extra_body.
        client = CapturingClient(
            response=fake_message([fake_text_block("Done, Master.")], usage=fake_usage())
        )
        provider = make_provider(client=client)
        provider.complete([{"role": "user", "content": "hi"}], tools=None)
        kwargs = client.kwargs
        self.assertNotIn("temperature", kwargs)
        self.assertEqual(kwargs["extra_body"], {"temperature": 0.35})

    def test_tools_sent_with_auto_tool_choice_when_provided(self):
        client = CapturingClient(
            response=fake_message([fake_text_block("Done, Master.")], usage=fake_usage())
        )
        provider = make_provider(client=client)
        provider.complete(
            [{"role": "user", "content": "hi"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "t",
                        "description": "d",
                        "parameters": {"type": "object", "properties": {}},
                    },
                }
            ],
        )
        kwargs = client.kwargs
        self.assertEqual(kwargs["tool_choice"], {"type": "auto"})
        self.assertEqual(kwargs["tools"][0]["name"], "t")

    def test_no_tool_choice_without_tools(self):
        client = CapturingClient(
            response=fake_message([fake_text_block("Done, Master.")], usage=fake_usage())
        )
        provider = make_provider(client=client)
        provider.complete([{"role": "user", "content": "hi"}], tools=None)
        self.assertNotIn("tool_choice", client.kwargs)
        self.assertNotIn("tools", client.kwargs)


class ResponseParsingTest:
    """Native Anthropic Message -> canonical LLMResponse."""

    def test_text_extraction(self):
        raw = fake_message([fake_text_block("All done, Master.")])
        res = make_provider().parse_response(raw)
        self.assertEqual(res.text, "All done, Master.")
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.provider, "anthropic")

    def test_multiple_text_blocks_joined(self):
        raw = fake_message([fake_text_block("one"), fake_text_block("two")])
        res = make_provider().parse_response(raw)
        self.assertEqual(res.text, "one\ntwo")

    def test_tool_use_block_to_canonical_tool_call(self):
        raw = fake_message(
            [fake_tool_use("call_7", "open_application", {"app_name": "steam"})],
            stop_reason="tool_use",
        )
        res = make_provider().parse_response(raw)
        self.assertEqual(len(res.tool_calls), 1)
        tc = res.tool_calls[0]
        self.assertEqual(tc.id, "call_7")
        self.assertEqual(tc.name, "open_application")
        self.assertEqual(json.loads(tc.arguments), {"app_name": "steam"})

    def test_stop_reason_mapping(self):
        cases = {
            "end_turn": "stop",
            "max_tokens": "length",
            "tool_use": "tool_calls",
            "refusal": "other",
            "pause_turn": "other",
            "model_context_window_exceeded": "other",
        }
        for raw_reason, normalized in cases.items():
            raw = fake_message([fake_text_block("x")], stop_reason=raw_reason)
            res = make_provider().parse_response(raw)
            self.assertEqual(res.finish_reason, normalized, raw_reason)
            self.assertEqual(res.raw_finish_reason, raw_reason)

    def test_empty_response_flagged(self):
        raw = fake_message([], stop_reason="end_turn")
        res = make_provider().parse_response(raw)
        self.assertEqual(res.status, "empty")
        self.assertEqual(res.text, "")

    def test_usage_normalized_with_computed_total(self):
        raw = fake_message([fake_text_block("x")], usage=fake_usage(12, 30))
        res = make_provider().parse_response(raw)
        self.assertEqual(res.usage.input_tokens, 12)
        self.assertEqual(res.usage.output_tokens, 30)
        self.assertEqual(res.usage.total_tokens, 42)

    def test_missing_usage_never_crashes(self):
        raw = fake_message([fake_text_block("x")], usage=None)
        res = make_provider().parse_response(raw)
        self.assertIsNone(res.usage)  # absent metadata stays None, never invented


class ErrorClassificationTest:
    """Provider SDK exceptions -> classified ProviderError, keys redacted."""

    def _classify(self, exc, api_key="sk-secret-anthropic"):
        provider = make_provider(api_key=api_key, model="m")
        with self.assertRaises(ProviderError) as ctx:
            provider.classify_exception(exc)
        return ctx.exception

    def test_authentication_error_redacts_key(self):
        exc = anthropic.AuthenticationError(
            "invalid x-api-key sk-secret-anthropic",
            response=httpx2.Response(401, request=httpx2.Request("POST", "https://x")),
            body=None,
        )
        err = self._classify(exc)
        self.assertEqual(err.kind, "auth")
        self.assertNotIn("sk-secret-anthropic", str(err))

    def test_rate_limit_error(self):
        exc = anthropic.RateLimitError(
            "429 too many",
            response=httpx2.Response(429, request=httpx2.Request("POST", "https://x")),
            body=None,
        )
        self.assertEqual(self._classify(exc).kind, "rate_limit")

    def test_connection_error(self):
        exc = anthropic.APIConnectionError(request=httpx2.Request("POST", "https://x"))
        self.assertEqual(self._classify(exc).kind, "connection")

    def test_context_length_bad_request(self):
        exc = anthropic.BadRequestError(
            "prompt is too long: 300000 tokens > 200000 maximum",
            response=httpx2.Response(400, request=httpx2.Request("POST", "https://x")),
            body=None,
        )
        self.assertEqual(self._classify(exc).kind, "context_length")

    def test_other_bad_request(self):
        exc = anthropic.BadRequestError(
            "max_tokens: Field required",
            response=httpx2.Response(400, request=httpx2.Request("POST", "https://x")),
            body=None,
        )
        self.assertEqual(self._classify(exc).kind, "invalid_request")

    def test_server_errors(self):
        for cls, status in (
            (anthropic.InternalServerError, 500),
            (anthropic.OverloadedError, 529),
        ):
            exc = cls(
                "upstream trouble",
                response=httpx2.Response(status, request=httpx2.Request("POST", "https://x")),
                body=None,
            )
            self.assertEqual(self._classify(exc).kind, "server")

    def test_generic_exception_unknown(self):
        self.assertEqual(self._classify(RuntimeError("boom")).kind, "unknown")


class AnthropicAdapterTest(
    SerializationTest,
    RequestBuildingTest,
    ResponseParsingTest,
    ErrorClassificationTest,
    unittest.TestCase,
):
    pass


if __name__ == "__main__":
    unittest.main()
