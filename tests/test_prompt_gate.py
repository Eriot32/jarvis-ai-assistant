"""Policy-gate prompt tests.

The model is told to defer to the running policy engine instead of deciding
from memory whether a call is gated. The approval mode is not baked into the
static header: the controller appends it as a runtime message just before the
user turn, so a mode change applies on the next turn even when earlier turns
hold refusals from the old mode.

No model, network, or file writes: ``load_config`` is patched.
"""
import unittest
from unittest import mock

from jarvis.agent import build_system_prompt
from jarvis.agent_controller import gate_status_message
from jarvis.config import APPROVAL_MODES


def status_for(mode):
    with mock.patch('jarvis.config.load_config',
                    return_value={'approval_mode': mode}):
        return gate_status_message()


class GatePromptTests(unittest.TestCase):
    def test_prompt_defers_to_the_gate_instead_of_a_static_rule(self):
        prompt = build_system_prompt('en')

        self.assertIn('Policy gate (live):', prompt)
        self.assertIn('That engine is the only authority.', prompt)
        self.assertNotIn('tools (Tier 2) require explicit user approval', prompt)

    def test_static_prompt_carries_no_approval_mode(self):
        self.assertNotIn('Current approval mode:', build_system_prompt('en'))
        self.assertNotIn('approval mode is', build_system_prompt('en'))

    def test_runtime_status_reflects_the_live_mode(self):
        self.assertIn('approval mode is ASK.', status_for('ask'))
        self.assertIn('approval mode is ALLOW.', status_for('allow'))
        self.assertIn('approval mode is DENY.', status_for('deny'))

    def test_every_mode_has_a_state_sentence(self):
        for mode in APPROVAL_MODES:
            status = status_for(mode)
            self.assertIn(f'approval mode is {mode.upper()}.', status)
            self.assertIn('attempt it and report', status)

    def test_runtime_status_overrides_earlier_turns(self):
        status = status_for('ask')
        self.assertIn('for this request only', status)
        self.assertIn('anything earlier in this conversation', status)
        self.assertIn('stale', status)

    def test_unknown_or_broken_config_falls_back_to_ask(self):
        self.assertIn('approval mode is ASK.', status_for('bogus'))

        with mock.patch('jarvis.config.load_config',
                        side_effect=RuntimeError('no config')):
            self.assertIn('approval mode is ASK.', gate_status_message())


if __name__ == '__main__':
    unittest.main()
