"""Pure helpers behind the Gemini model picker in Settings."""

import unittest

from jarvis.ui.dialogs.gemini_models import (
    MODEL_FIELD_DROPDOWN,
    MODEL_FIELD_ENTRY,
    GeminiModelState,
    model_choices,
    model_field_kind,
)


class ModelFieldKindTest(unittest.TestCase):
    def test_gemini_gets_a_dropdown(self):
        self.assertEqual(model_field_kind('gemini'), MODEL_FIELD_DROPDOWN)

    def test_other_providers_keep_the_manual_entry(self):
        for provider in ('openai', 'groq', 'openrouter', '', None):
            self.assertEqual(model_field_kind(provider), MODEL_FIELD_ENTRY)


class ModelChoicesTest(unittest.TestCase):
    def test_labels_show_the_id_when_there_is_no_display_name(self):
        self.assertEqual(
            model_choices([{'id': 'gemini-3-pro', 'name': 'gemini-3-pro'}]),
            [('gemini-3-pro', 'gemini-3-pro')],
        )

    def test_labels_keep_the_id_visible_for_readable_names(self):
        self.assertEqual(
            model_choices([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}]),
            [('Gemini 3 Pro (gemini-3-pro)', 'gemini-3-pro')],
        )

    def test_malformed_entries_are_skipped(self):
        self.assertEqual(
            model_choices([
                None, 'gemini', {'name': 'no id'}, {'id': ''},
                {'id': 'gemini-3-flash', 'name': None},
            ]),
            [('gemini-3-flash', 'gemini-3-flash')],
        )

    def test_duplicate_ids_are_listed_once(self):
        self.assertEqual(
            model_choices([
                {'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'},
                {'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'},
            ]),
            [('Gemini 3 Pro (gemini-3-pro)', 'gemini-3-pro')],
        )


class GeminiModelStateTest(unittest.TestCase):
    def test_nothing_is_valid_before_discovery(self):
        state = GeminiModelState()
        self.assertFalse(state.api_validated)
        self.assertFalse(state.model_validated)
        self.assertFalse(state.can_save)
        self.assertEqual(state.save_blocked_reason(),
                         'Validate the Gemini API key before saving.')

    def test_discovery_enables_saving_only_after_a_model_is_verified(self):
        state = GeminiModelState()
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        self.assertTrue(state.api_validated)
        self.assertFalse(state.can_save)
        self.assertEqual(state.save_blocked_reason(),
                         'Select a Gemini model before saving.')

        state.select_model('gemini-3-pro')
        self.assertFalse(state.can_save)
        self.assertEqual(state.save_blocked_reason(),
                         'Test the selected model before saving.')

        state.model_verified(True)
        self.assertTrue(state.can_save)
        self.assertEqual(state.save_blocked_reason(), '')

    def test_failed_model_test_keeps_saving_blocked(self):
        state = GeminiModelState()
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        state.select_model('gemini-3-pro')
        state.model_verified(False)
        self.assertFalse(state.can_save)

    def test_clearing_the_selection_blocks_saving_again(self):
        state = GeminiModelState()
        state.models_discovered(
            [{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        state.select_model('gemini-3-pro')
        state.model_verified(True)
        self.assertTrue(state.can_save)
        state.clear_selection()
        self.assertEqual(state.selected, '')
        self.assertFalse(state.can_save)
        self.assertEqual(
            state.save_blocked_reason(),
            'Select a Gemini model before saving.')

    def test_failed_discovery_clears_models_and_validation(self):
        state = GeminiModelState()
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        state.select_model('gemini-3-pro')
        state.model_verified(True)

        state.discovery_failed()

        self.assertFalse(state.api_validated)
        self.assertFalse(state.model_validated)
        self.assertEqual(state.choices, [])
        self.assertEqual(state.selected, '')
        self.assertFalse(state.can_save)

    def test_empty_discovery_is_not_api_validation(self):
        state = GeminiModelState()
        state.models_discovered([])
        self.assertFalse(state.api_validated)
        self.assertFalse(state.can_save)
        self.assertEqual(state.save_blocked_reason(),
                         'Validate the Gemini API key before saving.')

    def test_changing_the_api_key_resets_everything(self):
        state = GeminiModelState()
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        state.select_model('gemini-3-pro')
        state.model_verified(True)

        state.api_key_changed()

        self.assertFalse(state.api_validated)
        self.assertFalse(state.model_validated)
        self.assertEqual(state.choices, [])
        self.assertEqual(state.selected, '')
        self.assertFalse(state.can_save)

    def test_changing_the_model_only_resets_the_model_check(self):
        state = GeminiModelState()
        state.models_discovered([
            {'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'},
            {'id': 'gemini-3-flash', 'name': 'Gemini 3 Flash'},
        ])
        state.select_model('gemini-3-pro')
        state.model_verified(True)

        state.select_model('gemini-3-flash')

        self.assertTrue(state.api_validated)
        self.assertFalse(state.model_validated)
        self.assertEqual(state.selected, 'gemini-3-flash')
        self.assertFalse(state.can_save)

    def test_unknown_model_ids_are_rejected(self):
        state = GeminiModelState()
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        with self.assertRaises(ValueError):
            state.select_model('gemini-9-imaginary')

    def test_changing_provider_resets_the_gemini_state(self):
        state = GeminiModelState(saved_model='gemini-3-pro')
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        state.select_model('gemini-3-pro')
        state.model_verified(True)

        state.provider_changed()

        self.assertFalse(state.api_validated)
        self.assertFalse(state.model_validated)
        self.assertEqual(state.selected, '')

    def test_saved_model_is_restored_but_must_be_revalidated(self):
        state = GeminiModelState(saved_model='gemini-3-flash')
        state.models_discovered([
            {'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'},
            {'id': 'gemini-3-flash', 'name': 'Gemini 3 Flash'},
        ])

        self.assertEqual(state.selected, 'gemini-3-flash')
        self.assertTrue(state.api_validated)
        self.assertFalse(state.model_validated)
        self.assertFalse(state.can_save)

    def test_saved_model_missing_from_discovery_is_not_selected(self):
        state = GeminiModelState(saved_model='gemini-retired')
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        self.assertEqual(state.selected, '')
        self.assertFalse(state.can_save)

    def test_selected_model_can_be_read_back_after_reopen(self):
        state = GeminiModelState()
        state.models_discovered([{'id': 'gemini-3-pro', 'name': 'Gemini 3 Pro'}])
        state.select_model('gemini-3-pro')
        state.model_verified(True)
        self.assertEqual(state.selected, 'gemini-3-pro')
        self.assertEqual(state.value_for_save(), 'gemini-3-pro')


if __name__ == '__main__':
    unittest.main()
