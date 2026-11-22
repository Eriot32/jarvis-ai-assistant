"""Live provider checks against the real configured endpoint.

Opt-in on purpose: these calls cost tokens and need the network. They exist
because mocked adapters cannot tell whether a reply is actually cut short.

    PowerShell:  $env:JARVIS_LIVE_TESTS = '1'
    python -m unittest tests.test_live_llm -v

A truncated generation ends with ``finish_reason='length'``; a healthy one
with ``'stop'``. The key comes from Windows Credential Manager, never from
the repo.
"""
import os
import unittest

from jarvis.config import load_config
from jarvis.llm.credentials import CredentialStore, CredentialStoreError

LONG_PROMPT = (
    'Write a detailed technical explanation of TCP congestion control. '
    'Use at least 10 numbered sections, each with 4-6 sentences. '
    'Do not summarise or stop early.'
)
MIN_TEXT_CHARS = 2000


def live_settings():
    """Return (config, provider_id, api_key) or raise SkipTest."""
    if os.environ.get('JARVIS_LIVE_TESTS') != '1':
        raise unittest.SkipTest('set JARVIS_LIVE_TESTS=1 to run live provider tests')
    config = load_config()
    provider_id = (config.get('provider') or '').strip()
    model = (config.get('model') or '').strip()
    if not provider_id or not model:
        raise unittest.SkipTest('no provider/model configured')
    try:
        api_key = CredentialStore().get_key(provider_id)
    except CredentialStoreError as exc:
        raise unittest.SkipTest(f'credential storage unavailable: {exc}')
    if not api_key:
        raise unittest.SkipTest(f'no stored key for {provider_id}')
    return config, provider_id, api_key


def build_agent(config, provider_id, api_key):
    from jarvis.agent import JarvisAgent

    return JarvisAgent(
        provider=provider_id,
        api_key=api_key,
        base_url=config.get('base_url') or None,
        model=config.get('model'),
        output_cap=config.get('max_output_tokens') or 8192,
        extra_body=config.get('extra_body') or {},
    )


class LiveGenerationTest(unittest.TestCase):
    """Real request through the real agent gateway."""

    def test_agent_adapter_carries_configured_settings(self):
        config, provider_id, api_key = live_settings()
        agent = build_agent(config, provider_id, api_key)
        self.assertIsNotNone(agent._provider, 'agent built no provider')
        self.assertEqual(
            agent._provider.output_cap,
            int(config.get('max_output_tokens') or 8192),
        )
        self.assertEqual(
            agent._provider.extra_body,
            dict(config.get('extra_body') or {}),
        )

    def test_long_reply_is_not_cut_short(self):
        config, provider_id, api_key = live_settings()
        agent = build_agent(config, provider_id, api_key)

        streamed = []
        reasoning = []
        response = agent._create_chat_completion(
            [{'role': 'user', 'content': LONG_PROMPT}],
            tools=None,
            on_delta=streamed.append,
            on_reasoning=reasoning.append,
        )

        self.assertEqual(response.status, 'ok')
        self.assertEqual(
            response.finish_reason,
            'stop',
            msg=(
                f'generation stopped at raw={response.raw_finish_reason!r} '
                f'after {len(response.text)} chars'
            ),
        )
        self.assertGreater(
            len(response.text),
            MIN_TEXT_CHARS,
            'reply is shorter than a full answer should be',
        )
        self.assertEqual(''.join(streamed), response.text)
        self.assertTrue(''.join(reasoning), 'expected reasoning text')


if __name__ == '__main__':
    unittest.main()
