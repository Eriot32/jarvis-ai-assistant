"""Gemini provider adapter tests (mocked google-genai client).

Follows the shared adapter test pattern: plain mixins + one concrete
TestCase. Every test builds its own provider and fake client.
"""
import json
import unittest
from unittest import mock

from google.genai import errors as genai_errors, types as genai_types
import httpx2

from jarvis.llm.base import LLMResponse, ProviderError, ToolCall, Usage
from jarvis.llm.providers.gemini import DEFAULT_TIMEOUT_MS, GeminiProvider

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


class _FakePager:
    """Iterates pages the way the SDK Pager transparently fetches them."""

    def __init__(self, pages):
        self._pages = pages

    def __iter__(self):
        for page in self._pages:
            for model in page:
                yield model


class DiscoveryClient:
    """Fake genai client exposing models.list() and a tripwire generate."""

    def __init__(self, pages=None, error=None):
        self.list_configs = []
        self.generated = []
        self._pages = list(pages or [])
        self._error = error
        outer = self

        class _Models:
            def list(self, *, config=None):
                outer.list_configs.append(config)
                if outer._error is not None:
                    raise outer._error
                return _FakePager(outer._pages)

            def generate_content(self, **kwargs):
                outer.generated.append(kwargs)
                raise AssertionError('a connection test must not generate content')

        self.models = _Models()


def listed_model(name, display_name=None, actions=("generateContent",)):
    return genai_types.Model.model_construct(
        name=name,
        display_name=display_name,
        supported_actions=None if actions is None else list(actions),
    )


class TimeoutAndRetryTest:
    """HttpOptions.timeout is milliseconds and retries use SDK semantics."""

    def _options(self, **overrides):
        with mock.patch('jarvis.llm.providers.gemini.genai.Client') as client_cls:
            make_provider(**overrides).client
        return client_cls.call_args.kwargs['http_options']

    def test_default_timeout_is_sixty_seconds_in_milliseconds(self):
        self.assertEqual(DEFAULT_TIMEOUT_MS, 60_000)
        self.assertEqual(self._options().timeout, 60_000)

    def test_custom_timeout_is_passed_through_unchanged(self):
        self.assertEqual(self._options(timeout_ms=12_345).timeout, 12_345)

    def test_retry_attempts_count_the_original_request(self):
        self.assertEqual(self._options().retry_options.attempts, 2)
        self.assertEqual(self._options(max_retries=0).retry_options.attempts, 1)
        self.assertEqual(self._options(max_retries=2).retry_options.attempts, 3)

    def test_retry_policy_retries_only_transient_status_codes(self):
        retry = self._options().retry_options
        self.assertEqual(sorted(retry.http_status_codes),
                         [408, 429, 500, 502, 503, 504])
        self.assertGreaterEqual(retry.initial_delay, 1.0)
        self.assertGreater(retry.max_delay, retry.initial_delay)
        self.assertEqual(retry.exp_base, 2.0)

    def test_base_url_override_is_kept(self):
        self.assertEqual(
            self._options(base_url='https://proxy.local').base_url,
            'https://proxy.local')


class ModelDiscoveryTest:
    def _ids(self, models):
        return [model['id'] for model in models]

    def test_generate_content_models_are_returned_with_readable_names(self):
        client = DiscoveryClient(pages=[[
            listed_model('models/gemini-3-pro', 'Gemini 3 Pro'),
            listed_model('models/gemini-3-flash', None),
        ]])
        self.assertEqual(
            make_provider(client=client).list_models(),
            [{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'},
             {'id': 'gemini-3-flash', 'name': 'gemini-3-flash'}],
        )

    def test_publisher_model_paths_are_normalized(self):
        client = DiscoveryClient(pages=[[
            listed_model('publishers/google/models/gemini-3-pro')]])
        self.assertEqual(self._ids(make_provider(client=client).list_models()),
                         ['gemini-3-pro'])

    def test_models_without_generate_content_are_excluded(self):
        client = DiscoveryClient(pages=[[
            listed_model('models/text-embedding-004', actions=('embedContent',)),
            listed_model('models/gemini-embedding-001', actions=None),
            listed_model('models/gemini-3-pro'),
        ]])
        self.assertEqual(self._ids(make_provider(client=client).list_models()),
                         ['gemini-3-pro'])

    def test_non_text_generation_models_are_excluded(self):
        client = DiscoveryClient(pages=[[
            listed_model('models/gemini-2.5-flash-image'),
            listed_model('models/gemini-2.5-flash-preview-tts'),
            listed_model('models/gemini-2.5-flash'),
        ]])
        self.assertEqual(self._ids(make_provider(client=client).list_models()),
                         ['gemini-2.5-flash'])

    def test_pagination_collects_every_page(self):
        client = DiscoveryClient(pages=[
            [listed_model('models/gemini-3-pro')],
            [listed_model('models/gemini-3-flash')],
        ])
        self.assertEqual(
            self._ids(make_provider(client=client).list_models()),
            ['gemini-3-pro', 'gemini-3-flash'])
        self.assertEqual(client.list_configs, [{'page_size': 100}])

    def test_missing_name_and_missing_metadata_are_skipped(self):
        client = DiscoveryClient(pages=[[
            genai_types.Model.model_construct(
                name=None, supported_actions=['generateContent']),
            listed_model('models/gemini-3-pro'),
        ]])
        self.assertEqual(self._ids(make_provider(client=client).list_models()),
                         ['gemini-3-pro'])

    def test_empty_catalogue_is_empty(self):
        client = DiscoveryClient(pages=[[]])
        self.assertEqual(make_provider(client=client).list_models(), [])

    def test_api_errors_are_classified(self):
        error = genai_errors.ServerError(503, {'error': {'message': 'down'}})
        provider = make_provider(client=DiscoveryClient(error=error))
        with self.assertRaises(ProviderError) as ctx:
            provider.list_models()
        self.assertEqual(ctx.exception.kind, 'server')


class ConnectionTestTest:
    def _client(self, pages=None, error=None):
        return DiscoveryClient(pages=pages, error=error)

    def test_success_uses_model_discovery_without_generating(self):
        client = self._client(pages=[[listed_model('models/gemini-3-pro')]])
        ok, message = make_provider(client=client).test_connection()
        self.assertTrue(ok)
        self.assertIn('1', message)
        self.assertEqual(client.generated, [])
        self.assertEqual(len(client.list_configs), 1)

    def test_auth_failure_is_explained_and_redacted(self):
        error = genai_errors.ClientError(
            401, {'error': {'message': 'bad key g-key-123'}})
        ok, message = make_provider(
            client=self._client(error=error)).test_connection()
        self.assertFalse(ok)
        self.assertIn('api key', message.lower())
        self.assertNotIn('g-key-123', message)

    def test_timeout_is_reported_as_a_network_error(self):
        request = httpx2.Request(
            'GET', 'https://generativelanguage.googleapis.com/v1beta/models')
        error = httpx2.ReadTimeout('timed out', request=request)
        ok, message = make_provider(
            client=self._client(error=error)).test_connection()
        self.assertFalse(ok)
        self.assertIn('network', message.lower())

    def test_rate_limit_is_reported(self):
        error = genai_errors.ClientError(429, {'error': {'message': 'quota'}})
        ok, message = make_provider(
            client=self._client(error=error)).test_connection()
        self.assertFalse(ok)
        self.assertIn('rate limit', message.lower())

    def test_server_error_is_reported(self):
        error = genai_errors.ServerError(503, {'error': {'message': 'down'}})
        ok, message = make_provider(
            client=self._client(error=error)).test_connection()
        self.assertFalse(ok)
        self.assertIn('server error', message.lower())

    def test_invalid_request_points_at_the_configuration(self):
        error = genai_errors.ClientError(400, {'error': {'message': 'bad field'}})
        ok, message = make_provider(
            client=self._client(error=error)).test_connection()
        self.assertFalse(ok)
        self.assertIn('model', message.lower())

    def test_no_text_models_is_not_a_successful_configuration(self):
        ok, message = make_provider(
            client=self._client(pages=[[]])).test_connection()
        self.assertFalse(ok)
        self.assertIn('no text-generation models', message.lower())

    def test_unknown_failures_do_not_leak_details(self):
        ok, message = make_provider(
            client=self._client(error=ValueError('socket blew up'))).test_connection()
        self.assertFalse(ok)
        self.assertNotIn('socket blew up', message)


class DiscoverModelsTest:
    def test_discovery_returns_models_without_generating(self):
        client = DiscoveryClient(pages=[[
            listed_model('models/gemini-3-pro', 'Gemini 3 Pro')]])
        ok, message, models = make_provider(client=client).discover_models()
        self.assertTrue(ok)
        self.assertIn('1 text models', message)
        self.assertEqual(models, [{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        self.assertEqual(client.generated, [])

    def test_auth_failure_returns_no_models_and_no_key(self):
        error = genai_errors.ClientError(
            401, {'error': {'message': 'bad key g-key-123'}})
        ok, message, models = make_provider(
            client=DiscoveryClient(error=error)).discover_models()
        self.assertFalse(ok)
        self.assertEqual(models, [])
        self.assertNotIn('g-key-123', message)

    def test_empty_discovery_is_reported_as_a_failure(self):
        ok, message, models = make_provider(
            client=DiscoveryClient(pages=[[]])).discover_models()
        self.assertFalse(ok)
        self.assertEqual(models, [])
        self.assertIn('no text-generation models', message.lower())

    def test_connection_test_stays_discovery_only(self):
        client = DiscoveryClient(pages=[[listed_model('models/gemini-3-pro')]])
        make_provider(client=client).test_connection()
        self.assertEqual(client.generated, [])


class SelectedModelTest:
    def _provider(self, client, model='gemini-3-pro'):
        return make_provider(client=client, model=model)

    def test_smallest_generation_request_validates_the_model(self):
        client = CapturingClient(response=raw_response([part(text='p')]))
        ok, message = self._provider(client).test_model()
        self.assertTrue(ok)
        self.assertIn('gemini-3-pro', message)
        kwargs = client.kwargs
        self.assertEqual(kwargs['model'], 'gemini-3-pro')
        self.assertNotIn('config', kwargs)
        self.assertEqual(
            kwargs['contents'][0].parts[0].text,
            'Explain how AI works in a few words')

    def test_generation_only_needs_the_client_without_discovery(self):
        client = CapturingClient(response=raw_response([part(text='p')]))
        ok, _ = self._provider(client).test_model()
        self.assertTrue(ok)
        self.assertFalse(hasattr(client.models, 'list'))

    def test_unknown_model_is_explained(self):
        error = genai_errors.ClientError(
            404, {'error': {'message': 'model not found'}})
        ok, message = self._provider(
            CapturingClient(error=error)).test_model()
        self.assertFalse(ok)
        self.assertIn('model', message.lower())

    def test_auth_failure_is_redacted(self):
        error = genai_errors.ClientError(
            401, {'error': {'message': 'bad key g-key-123'}})
        ok, message = self._provider(
            CapturingClient(error=error)).test_model()
        self.assertFalse(ok)
        self.assertIn('api key', message.lower())
        self.assertNotIn('g-key-123', message)

    def test_rate_limit_is_reported(self):
        error = genai_errors.ClientError(429, {'error': {'message': 'quota'}})
        ok, message = self._provider(
            CapturingClient(error=error)).test_model()
        self.assertFalse(ok)
        self.assertIn('rate limit', message.lower())

    def test_timeout_is_reported_as_a_network_error(self):
        request = httpx2.Request(
            'POST', 'https://generativelanguage.googleapis.com/v1beta/models')
        error = httpx2.ReadTimeout('timed out', request=request)
        ok, message = self._provider(
            CapturingClient(error=error)).test_model()
        self.assertFalse(ok)
        self.assertIn('network', message.lower())

    def test_blocked_or_empty_response_is_not_a_pass(self):
        client = CapturingClient(response=raw_response([], finish='SAFETY'))
        ok, message = self._provider(client).test_model()
        self.assertFalse(ok)
        self.assertIn('no content', message.lower())


class GeminiAdapterTest(SerializationTest, RequestBuildingTest,
                        ResponseParsingTest, ErrorClassificationTest,
                        TimeoutAndRetryTest, ModelDiscoveryTest,
                        ConnectionTestTest, DiscoverModelsTest,
                        SelectedModelTest, unittest.TestCase):
    pass


class HTTPStatusCodeClassificationTest(unittest.TestCase):
    """Every documented HTTP status maps to the right error kind."""

    def _kind(self, code):
        if code < 500:
            exc = genai_errors.ClientError(code, {"error": {"message": "boom"}})
        else:
            exc = genai_errors.ServerError(code, {"error": {"message": "down"}})
        return make_provider().classify_exception(exc).kind

    def test_all_four_hundred_statuses_are_classified(self):
        expectations = {
            400: "invalid_request",
            401: "auth",
            403: "auth",
            404: "invalid_request",
            408: "invalid_request",
            429: "rate_limit",
        }
        for code, expected in expectations.items():
            with self.subTest(code=code):
                self.assertEqual(self._kind(code), expected)

    def test_all_five_hundred_statuses_are_classified(self):
        for code in (500, 502, 503, 504):
            with self.subTest(code=code):
                self.assertEqual(self._kind(code), "server")

    def test_every_status_message_keeps_the_api_key_redacted(self):
        for code in (400, 401, 403, 404, 408, 429, 500, 502, 503, 504):
            with self.subTest(code=code):
                if code < 500:
                    exc = genai_errors.ClientError(
                        code, {"error": {"message": "leaked g-key-123"}})
                else:
                    exc = genai_errors.ServerError(
                        code, {"error": {"message": "leaked g-key-123"}})
                error = make_provider().classify_exception(exc)
                self.assertNotIn("g-key-123", str(error))
                self.assertNotIn("g-key-123",
                                 getattr(error, "user_message", str(error)))


class RealisticResponseTest(unittest.TestCase):
    """SDK responses shaped like the ones the live API sends."""

    def test_long_markdown_response_is_kept_intact(self):
        text = (
            "# Report\n\n| item | value |\n|---|---|\n| cpu | 42 |\n\n"
            + "```python\n" + "print('x')\n" * 6 + "```\n\n"
            + "- \"quoted\" item\n" * 8
            + r"$$\int_0^1 x^2\,dx = \tfrac{1}{3}$$\n"
        )
        for _ in range(200):
            text += "Repetitive pipeline note that keeps the response large.\n"
        self.assertGreater(len(text), 3000)
        parsed = make_provider().parse_response(
            raw_response([part(text=text)], finish="STOP"))
        self.assertEqual(parsed.text, text)
        self.assertEqual(parsed.status, "ok")
        self.assertEqual(parsed.finish_reason, "stop")

    def test_multiple_parts_are_joined_in_order(self):
        first, second = "First sentence.", "tail " * 2000
        parsed = make_provider().parse_response(
            raw_response([part(text=first), part(text=second)], finish="STOP"))
        self.assertEqual(parsed.text, first + "\n" + second)

    def test_empty_parts_report_empty_status(self):
        parsed = make_provider().parse_response(raw_response([], finish="SAFETY"))
        self.assertEqual(parsed.status, "empty")
        parsed = make_provider().parse_response(raw_response([part()], finish="SAFETY"))
        self.assertEqual(parsed.status, "empty")

    def test_usage_metadata_and_max_tokens_finish_are_normalized(self):
        usage = genai_types.GenerateContentResponseUsageMetadata.model_construct(
            prompt_token_count=17,
            candidates_token_count=4096,
            total_token_count=4113)
        parsed = make_provider().parse_response(
            raw_response([part(text="ok")], finish="MAX_TOKENS", usage=usage))
        self.assertEqual(parsed.finish_reason, "length")
        self.assertEqual(parsed.usage.input_tokens, 17)
        self.assertEqual(parsed.usage.output_tokens, 4096)
        self.assertEqual(parsed.usage.total_tokens, 4113)

    def test_tool_call_parts_and_finish_reason_are_normalized(self):
        raw = raw_response(
            [fc_part("open_application", {"app_name": "Notepad"}, "call_7")],
            finish="STOP")
        parsed = make_provider().parse_response(raw)
        self.assertEqual(parsed.finish_reason, "tool_calls")
        self.assertEqual([call.name for call in parsed.tool_calls],
                         ["open_application"])


if __name__ == "__main__":
    unittest.main()
