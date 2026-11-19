"""Pure rules behind the provider-specific model field in Settings."""

MODEL_FIELD_ENTRY = 'entry'
MODEL_FIELD_DROPDOWN = 'dropdown'


def model_field_kind(provider_id):
    """Only Gemini discovers models, so only Gemini gets a dropdown."""
    normalized = (provider_id or '').strip().lower()
    return MODEL_FIELD_DROPDOWN if normalized == 'gemini' else MODEL_FIELD_ENTRY


def model_choices(models):
    """Return (label, model id) pairs, keeping the id visible in the label."""
    choices = []
    seen = set()
    for model in models or ():
        if not isinstance(model, dict):
            continue
        model_id = str(model.get('id') or '').strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        name = str(model.get('name') or '').strip()
        if not name or name == model_id:
            choices.append((model_id, model_id))
        else:
            choices.append((f'{name} ({model_id})', model_id))
    return choices


class GeminiModelState:
    """Two-stage validation state for the Gemini API key and model.

    Discovery proves the key works. It does not prove the chosen model can
    generate, so both stages must pass before Settings may save.
    """

    def __init__(self, saved_model=''):
        self.saved_model = (saved_model or '').strip()
        self.models = []
        self.choices = []
        self.selected = ''
        self.api_validated = False
        self.model_validated = False

    def _reset(self):
        self.models = []
        self.choices = []
        self.selected = ''
        self.api_validated = False
        self.model_validated = False

    def provider_changed(self):
        self.saved_model = ''
        self._reset()

    def api_key_changed(self):
        self._reset()

    def discovery_failed(self):
        self._reset()

    def models_discovered(self, models):
        self.models = list(models or [])
        self.choices = model_choices(self.models)
        self.api_validated = bool(self.choices)
        self.model_validated = False
        model_ids = [model_id for _label, model_id in self.choices]
        self.selected = (
            self.saved_model if self.saved_model in model_ids else '')

    def select_model(self, model_id):
        model_ids = [model_id_ for _label, model_id_ in self.choices]
        if model_id not in model_ids:
            raise ValueError(f'Unknown Gemini model: {model_id}')
        if model_id != self.selected:
            self.model_validated = False
        self.selected = model_id

    def clear_selection(self):
        self.selected = ''
        self.model_validated = False

    def model_verified(self, ok):
        self.model_validated = bool(ok) and bool(self.selected)

    @property
    def can_save(self):
        return self.api_validated and self.model_validated and bool(self.selected)

    def value_for_save(self):
        return self.selected

    def save_blocked_reason(self):
        if not self.api_validated:
            return 'Validate the Gemini API key before saving.'
        if not self.selected:
            return 'Select a Gemini model before saving.'
        if not self.model_validated:
            return 'Test the selected model before saving.'
        return ''
