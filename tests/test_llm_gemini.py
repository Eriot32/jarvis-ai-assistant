"""Gemini provider adapter tests (mocked google-genai client).

Follows the shared adapter test pattern: plain mixins + one concrete
TestCase. Every test builds its own provider and fake client.
"""
import json
import unittest

from google.genai import errors as genai_errors, types as genai_types
import httpx2

from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.providers.gemini import GeminiProvider

TOOLS_SCHEMA = [
    {"type": "function", "function": {"name": "open_application",
     "description": "Open an app", "parameters": {"type": "object", "properties": {}}}},
]


def make_provider(**overrides):
    kwargs = dict(api_key="g-key-123", model="gemini-3-pro")
    kwargs.update(overrides)
    return GeminiProvider(**kwargs)


class CapturingClient:
    """Fake genai client: records generate_content kwargs."""

    def __init__(self, response=None, error=None):
        self._response = response
        self._error = error
        self.kwargs = None
        models = self
        class _Models:
            def generate_content(self, **kwargs):
                models.kwargs = kwargs
                if error is not None:
                    raise error
                return response
        self.models = _Models()


def part(**kwargs):
    return genai_types.Part.model_construct(**kwargs)


def content(role, parts):
    return types.Content.model_construct(role=role, parts=parts)


def raw_response(parts=None, finish="STOP", usage=None, model_version="gemini-3-pro-001"):
    cand = genai_types.Candidate.model_construct(
        content=genai_types.Content.model_construct(role="model", parts=parts or []),
        finish_reason=genai_types.FinishReason[finish] if finish else None,
    )
    raw = genai_types.GenerateContentResponse.model_construct(
        candidates=[cand], model_version=model_version)
    if usage is not None:
        raw.usage_metadata = usage
    return raw


def fc_part(name, args, call_id=None):
    return part(function_call=genai_types.FunctionCall.model_construct(
        id=call_id, name=name, args=args))


class SerializationTest:
    def test_system_extracted(self):
        system, contents = make_provider().serialize_messages(
            [{"role": "system", "content": "be nice"},
             {"role": "user", "content": "hi"}])
        self.assertEqual(system, "be nice")
        self.assertEqual(len(contents), 1)
        self.assertEqual(contents[0].role, "user")

    def test_user_text(self):
        _, contents = make_provider().serialize_messages(
            [{"role": "user", "content": "hello"}])
        self.assertEqual(contents[0].parts[0].text, "hello")

    def test_assistant_maps_to_model_role(self):
        _, contents = make_provider().serialize_messages(
            [{"role": "assistant", "content": "done"}])
        self.assertEqual(contents[0].role, "model")
        self.assertEqual(contents[0].parts[0].text, "done")

    def test_assistant_tool_call_becomes_function_call_part(self):
        _, contents = make_provider().serialize_messages(
            [{"role": "assistant", "content": "",
              "tool_calls": [{"id": "call_1", "type": "function",
                              "function": {"name": "open_application",
                                           "arguments": '{"app_name": "steam"}'}}]}])
        call = contents[0].parts[0].function_call
        self.assertEqual(call.name, "open_application")
        self.assertEqual(call.args, {"app_name": "steam"})
        self.assertEqual(call.id, "call_1")

    def test_tool_result_becomes_function_response_part(self):
        _, contents = make_provider().serialize_messages(
            [{"role": "tool", "tool_call_id": "call_1", "name": "open_application",
              "content": "Opened."}])
        resp = contents[0].parts[0].function_response
        self.assertEqual(resp.id, "call_1")
        self.assertEqual(resp.name, "open_application")
        self.assertEqual(resp.response, {"result": "Opened."})

    def test_consecutive_same_role_merged(self):
        _, contents = make_provider().serialize_messages(
            [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}])
        self.assertEqual(len(contents), 1)
        self.assertEqual(len(contents[0].parts), 2)


class RequestBuildingTest:
    def test_complete_builds_request_with_config(self):
        client = CapturingClient(response=raw_response(parts=[part(text="hi")]))
        provider = make_provider(client=client)
        provider.complete([{"role": "user", "content": "hi"}], None)
        kwargs = client.kwargs
        self.assertEqual(kwargs["model"], "gemini-3-pro")
        cfg = kwargs["config"]
        self.assertEqual(cfg.temperature, 0.35)
        self.assertEqual(cfg.max_output_tokens, 500)
        self.assertIsNone(cfg.tools)
        self.assertIsNone(cfg.tool_config)

    def test_tools_sent_with_auto_config_and_automation_disabled(self):
        client = CapturingClient(response=raw_response(parts=[part(text="hi")]))
        make_provider(client=client).complete(
            [{"role": "user", "content": "hi"}], TOOLS_SCHEMA)
        cfg = client.kwargs["config"]
        self.assertEqual(len(cfg.tools), 1)
        decl = cfg.tools[0].function_declarations[0]
        self.assertEqual(decl.name, "open_application")
        self.assertEqual(decl.parameters_json_schema, {"type": "object", "properties": {}})
        self.assertEqual(cfg.tool_config.function_calling_config.mode, "AUTO")
        self.assertTrue(cfg.automatic_function_calling.disable)
        self.assertFalse(cfg.automatic_continuation)

    def test_injected_client_is_used(self):
        client = CapturingClient(response=raw_response(parts=[part(text="hi")]))
        make_provider(client=client).complete([{"role": "user", "content": "x"}], None)
        self.assertIsNotNone(client.kwargs)


class ResponseParsingTest:
    def test_text_only_response(self):
        raw = raw_response(parts=[part(text="All done, Master.")])
        res = make_provider().parse_response(raw)
        self.assertIsInstance(res, LLMResponse)
        self.assertEqual(res.text, "All done, Master.")
        self.assertEqual(res.tool_calls, ())
        self.assertEqual(res.finish_reason, "stop")
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.provider, "gemini")
        self.assertEqual(res.model, "gemini-3-pro-001")

    def test_function_calls_normalized_with_synthesized_ids(self):
        raw = raw_response(parts=[fc_part("open_application", {"app_name": "steam"}),
                                  fc_part("set_volume", {"level": "30"})])
        res = make_provider().parse_response(raw)
        self.assertEqual(res.finish_reason, "tool_calls")
        self.assertEqual(len(res.tool_calls), 2)
        self.assertIsInstance(res.tool_calls[0], ToolCall)
        self.assertEqual(res.tool_calls[0].id, "call_0")
        self.assertEqual(res.tool_calls[1].id, "call_1")
        self.assertEqual(json.loads(res.tool_calls[0].arguments), {"app_name": "steam"})

    def test_real_call_id_preserved(self):
        raw = raw_response(parts=[fc_part("open_application", {}, call_id="abc-9")])
        res = make_provider().parse_response(raw)
        self.assertEqual(res.tool_calls[0].id, "abc-9")

    def test_malformed_function_call_flagged(self):
        raw = raw_response(parts=[], finish="MALFORMED_FUNCTION_CALL")
        res = make_provider().parse_response(raw)
        self.assertEqual(res.status, "malformed")
        self.assertEqual(res.finish_reason, "other")
        self.assertEqual(res.raw_finish_reason, "MALFORMED_FUNCTION_CALL")

    def test_max_tokens_finish_reason(self):
        res = make_provider().parse_response(
            raw_response(parts=[part(text="partial")], finish="MAX_TOKENS"))
        self.assertEqual(res.finish_reason, "length")

    def test_safety_finish_reason_maps_other(self):
        res = make_provider().parse_response(
            raw_response(parts=[part(text="x")], finish="SAFETY"))
        self.assertEqual(res.finish_reason, "other")

    def test_usage_metadata_normalized(self):
        usage = genai_types.GenerateContentResponseUsageMetadata.model_construct(
            prompt_token_count=11, candidates_token_count=7, total_token_count=18)
        res = make_provider().parse_response(raw_response(usage=usage))
        self.assertEqual(res.usage, Usage(input_tokens=11, output_tokens=7, total_tokens=18))

    def test_missing_usage_is_none(self):
        res = make_provider().parse_response(raw_response())
        self.assertIsNone(res.usage)

    def test_empty_response(self):
        res = make_provider().parse_response(raw_response(parts=[]))
        self.assertEqual(res.status, "empty")
        self.assertEqual(res.text, "")


class ErrorClassificationTest:
    def _raises(self, error):
        return make_provider(client=CapturingClient(error=error)).complete(
            [{"role": "user", "content": "hi"}], None)

    def test_rate_limit(self):
        err = genai_errors.ClientError(429, {"error": {"message": "quota"}})
        with self.assertRaises(ProviderError) as ctx:
            self._raises(err)
        self.assertEqual(ctx.exception.kind, "rate_limit")

    def test_auth(self):
        err = genai_errors.ClientError(401, {"error": {"message": "bad key g-key-123"}})
        with self.assertRaises(ProviderError) as ctx:
            self._raises(err)
        self.assertEqual(ctx.exception.kind, "auth")
        self.assertNotIn("g-key-123", str(ctx.exception))

    def test_context_length(self):
        err = genai_errors.ClientError(400, {"error": {"message": "maximum context length exceeded"}})
        with self.assertRaises(ProviderError) as ctx:
            self._raises(err)
        self.assertEqual(ctx.exception.kind, "context_length")

    def test_invalid_request(self):
        err = genai_errors.ClientError(400, {"error": {"message": "bad field"}})
        with self.assertRaises(ProviderError) as ctx:
            self._raises(err)
        self.assertEqual(ctx.exception.kind, "invalid_request")

    def test_server_error(self):
        err = genai_errors.ServerError(503, {"error": {"message": "down"}})
        with self.assertRaises(ProviderError) as ctx:
            self._raises(err)
        self.assertEqual(ctx.exception.kind, "server")

    def test_connection_error(self):
        request = httpx2.Request("POST", "https://generativelanguage.googleapis.com")
        with self.assertRaises(ProviderError) as ctx:
            self._raises(httpx2.ConnectError("refused", request=request))
        self.assertEqual(ctx.exception.kind, "connection")


class GeminiAdapterTest(SerializationTest, RequestBuildingTest,
                        ResponseParsingTest, ErrorClassificationTest,
                        unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
