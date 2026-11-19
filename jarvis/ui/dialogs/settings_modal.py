"""AI service settings modal: provider + model + key + optional endpoint.

Used on first run (boot configuration) and via the gear button. There is no
default provider or model: the dropdown starts at an explicit "not
configured" placeholder and the model field starts blank. API keys are
stored only in Windows Credential Manager (fail closed); config.json keeps
provider/model/base_url and never the key.
"""

import os
import threading

import customtkinter as ctk

from jarvis.config import DATA_DIR, save_config
from jarvis.llm.credentials import CredentialStore, CredentialStoreError
from jarvis.llm.manager import apply_settings
from jarvis.translation import LANGUAGE_LABELS
from jarvis.ui.dialogs.gemini_models import (
    MODEL_FIELD_DROPDOWN,
    GeminiModelState,
    model_field_kind,
)
from jarvis.ui.theme import (
    COLOR_CANVAS,
    COLOR_CARD,
    COLOR_CRIMSON,
    COLOR_CYAN,
    COLOR_EMERALD,
    COLOR_FIELD,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)

PROVIDER_LABELS = {
    'openai': 'OpenAI',
    'gemini': 'Google Gemini',
    'groq': 'Groq',
    'openrouter': 'OpenRouter',
}
NOT_CONFIGURED = '— not configured —'
MODEL_HINT_LOCKED = '— validate API key first —'
MODEL_HINT_SELECT = '— select a model —'


def open_settings_modal(deck, initial=False):
    """Provider + model + key setup. Used on first run and via the gear button."""
    modal = ctk.CTkToplevel(deck)
    modal.title("J.A.R.V.I.S. — AI Service Settings")
    modal.geometry("560x560")
    modal.configure(fg_color=COLOR_CANVAS)
    modal.grab_set()
    modal.focus_set()

    store = CredentialStore()

    header = ctk.CTkLabel(
        modal,
        text="Boot configuration" if initial else "AI Service Settings",
        font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
        text_color=COLOR_CYAN,
    )
    header.pack(pady=(18, 2))

    sub = ctk.CTkLabel(
        modal,
        text=(
            "Pick an AI provider, then choose a model and add your API key.\n"
            "The key is stored in Windows Credential Manager — never in config.json."
        ),
        font=ctk.CTkFont(family="Segoe UI", size=11),
        text_color=COLOR_TEXT_SECONDARY,
        justify="center",
    )
    sub.pack(padx=30, pady=(0, 12))

    def _field_row(label_text):
        box = ctk.CTkFrame(modal, fg_color="transparent")
        box.pack(fill="x", padx=34, pady=4)
        lbl = ctk.CTkLabel(
            box, text=label_text, width=110, anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_PRIMARY,
        )
        lbl.pack(side="left")
        return box

    def _field(label_text, entry_widget):
        box = _field_row(label_text)
        entry_widget.pack(side="left", padx=6)
        return entry_widget

    def _make_entry(placeholder, show="", width=310, master=None):
        return ctk.CTkEntry(
            master or modal,
            width=width,
            placeholder_text=placeholder,
            show=show,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            fg_color="#292E38",
            border_color="#343B48",
            text_color=COLOR_TEXT_PRIMARY,
        )

    provider_menu = ctk.CTkOptionMenu(
        modal,
        width=310,
        values=[NOT_CONFIGURED] + list(PROVIDER_LABELS.values()),
        command=lambda _label: _on_provider_change(),
        font=ctk.CTkFont(family="Segoe UI", size=12),
        fg_color="#292E38",
        button_color="#343B48",
        button_hover_color="#3E4654",
        text_color=COLOR_TEXT_PRIMARY,
    )
    saved_provider = (deck.config.get('provider') or '').strip().lower()
    if saved_provider in PROVIDER_LABELS:
        provider_menu.set(PROVIDER_LABELS[saved_provider])

    entry_key = _make_entry('', show='•')
    entry_url = _make_entry('Optional — leave blank for the provider default')

    saved_language = deck.config.get('language', 'auto')
    language_menu = ctk.CTkOptionMenu(
        modal,
        width=310,
        values=list(LANGUAGE_LABELS.values()),
        font=ctk.CTkFont(family="Segoe UI", size=12),
        fg_color="#292E38",
        button_color="#343B48",
        button_hover_color="#3E4654",
        text_color=COLOR_TEXT_PRIMARY,
    )
    language_menu.set(LANGUAGE_LABELS.get(saved_language, LANGUAGE_LABELS['auto']))

    _field("Provider", provider_menu)
    model_row = _field_row("Model")
    entry_model = _make_entry('model-id', master=model_row)
    model_menu = ctk.CTkOptionMenu(
        model_row,
        width=250,
        values=[MODEL_HINT_LOCKED],
        command=lambda label: _on_model_pick(label),
        font=ctk.CTkFont(family="Segoe UI", size=12),
        fg_color=COLOR_FIELD,
        button_color=COLOR_FIELD,
        button_hover_color=COLOR_CARD,
        text_color=COLOR_TEXT_PRIMARY,
    )
    btn_model_test = ctk.CTkButton(
        model_row,
        text="✓ Test model",
        font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
        fg_color=COLOR_FIELD,
        hover_color=COLOR_CARD,
        text_color=COLOR_CYAN,
        height=28,
        width=96,
        corner_radius=8,
        command=lambda: _on_test_model(),
    )
    _field("API key", entry_key)
    _field("Endpoint", entry_url)
    _field("Language", language_menu)

    gemini_state = GeminiModelState(
        saved_model=(deck.config.get('model') or '').strip()
        if saved_provider == 'gemini' else '')
    if deck.config.get('base_url'):
        entry_url.insert(0, deck.config['base_url'])
    if saved_provider != 'gemini' and deck.config.get('model'):
        entry_model.insert(0, deck.config['model'])

    def _current_provider_id():
        return next(
            (pid for pid, label in PROVIDER_LABELS.items()
             if provider_menu.get() == label),
            ''
        )

    def _label_for_model(model_id):
        return next(
            (label for label, mid in gemini_state.choices if mid == model_id),
            MODEL_HINT_SELECT,
        )

    def _refresh_model_test_button():
        ready = (_current_provider_id() == 'gemini'
                 and gemini_state.api_validated
                 and bool(gemini_state.selected))
        btn_model_test.configure(state='normal' if ready else 'disabled')

    def _refresh_save_state():
        if _current_provider_id() != 'gemini':
            btn_save.configure(state='normal')
            return
        btn_save.configure(state='normal' if gemini_state.can_save else 'disabled')

    def _reset_model_menu(show_saved=True):
        saved = gemini_state.saved_model if show_saved else ''
        values = [saved] if saved else [MODEL_HINT_LOCKED]
        model_menu.configure(values=values, state='disabled')
        model_menu.set(values[0])
        _refresh_model_test_button()

    def _show_model_widget():
        if model_field_kind(_current_provider_id()) == MODEL_FIELD_DROPDOWN:
            entry_model.pack_forget()
            model_menu.pack(side='left', padx=(0, 6))
            btn_model_test.pack(side='left')
        else:
            model_menu.pack_forget()
            btn_model_test.pack_forget()
            entry_model.pack(side='left', padx=6)

    def _on_provider_change(_label=None):
        gemini_state.provider_changed()
        _reset_model_menu()
        _show_model_widget()
        _refresh_key_placeholder(_current_provider_id())
        _refresh_save_state()

    def _on_model_pick(label):
        if _current_provider_id() != 'gemini':
            return
        model_id = next(
            (mid for choice_label, mid in gemini_state.choices
             if choice_label == label),
            None,
        )
        if not model_id:
            gemini_state.clear_selection()
            _refresh_model_test_button()
            _refresh_save_state()
            lbl_status.configure(
                text="Select a model and test it before saving.",
                text_color=COLOR_TEXT_SECONDARY,
            )
            return
        gemini_state.select_model(model_id)
        _refresh_model_test_button()
        _refresh_save_state()
        lbl_status.configure(
            text=f"Selected {model_id}. Test it before saving.",
            text_color=COLOR_TEXT_SECONDARY,
        )

    key_snapshot = {'value': entry_key.get()}

    def _on_key_typed(_event=None):
        if _current_provider_id() != 'gemini':
            return
        current = entry_key.get()
        if current == key_snapshot['value']:
            return
        key_snapshot['value'] = current
        gemini_state.api_key_changed()
        _reset_model_menu(show_saved=False)
        _refresh_save_state()

    def _refresh_key_placeholder(provider_id):
        try:
            saved = store.get_key(provider_id) or '' if provider_id else ''
        except CredentialStoreError:
            saved = None
        if saved is None:
            entry_key.configure(placeholder_text='credential storage unavailable')
        elif saved:
            entry_key.configure(placeholder_text='•••• saved — type to replace')
        else:
            entry_key.configure(placeholder_text='sk-...')
        entry_key.delete(0, 'end')

    _refresh_key_placeholder(saved_provider)
    entry_key.bind('<KeyRelease>', _on_key_typed)

    lbl_status = ctk.CTkLabel(
        modal,
        text="",
        font=ctk.CTkFont(family="Segoe UI", size=11),
        text_color=COLOR_TEXT_SECONDARY,
        wraplength=480,
        justify="center",
    )
    lbl_status.pack(pady=(6, 2))

    lbl_path = ctk.CTkLabel(
        modal,
        text=f"All data stays inside: {DATA_DIR}",
        font=ctk.CTkFont(family="Segoe UI", size=10),
        text_color=COLOR_TEXT_SECONDARY,
    )
    lbl_path.pack(side="bottom", pady=(0, 12))
    lbl_path.configure(wraplength=520)

    def _collect():
        provider_id = _current_provider_id()
        return {
            'provider': provider_id,
            'model': (gemini_state.value_for_save()
                      if provider_id == 'gemini' else entry_model.get().strip()),
            'base_url': entry_url.get().strip(),
            'api_key': entry_key.get().strip(),
        }

    test_state = {'busy': False}

    def _resolve_test_key(values):
        if values['api_key']:
            return values['api_key']
        try:
            return store.get_key(values['provider']) or ''
        except CredentialStoreError:
            return ''

    def _set_status(text, color):
        lbl_status.configure(text=text, text_color=color)

    def _busy_start():
        entry_key.configure(state="disabled")
        btn_test.configure(state="disabled", text="⏳ Testing…")
        btn_model_test.configure(state="disabled")
        test_state['busy'] = True

    def _busy_end():
        entry_key.configure(state="normal")
        btn_test.configure(state="normal", text="⑂ Test connection")
        if _current_provider_id() == 'gemini':
            model_menu.configure(
                state="normal" if gemini_state.api_validated else "disabled")
        _refresh_model_test_button()
        test_state['busy'] = False

    def _run_test(values):
        ok, message = deck.agent.test_connection(
            api_key=_resolve_test_key(values),
            base_url=values['base_url'],
            model=values['model'],
            provider=values['provider'],
        )
        modal.after(0, lambda: _finish_test(ok, message))

    def _finish_test(ok, message):
        _busy_end()
        _set_status(message, COLOR_EMERALD if ok else COLOR_CRIMSON)

    def _run_gemini_discovery(values, api_key):
        ok, message, models = deck.agent.fetch_models(
            api_key=api_key,
            base_url=values['base_url'],
            provider='gemini',
        )
        modal.after(0, lambda: _finish_gemini_discovery(ok, message, models))

    def _finish_gemini_discovery(ok, message, models):
        _busy_end()
        if _current_provider_id() != 'gemini':
            return
        if not ok or not models:
            gemini_state.discovery_failed()
            model_menu.configure(values=[MODEL_HINT_LOCKED], state="disabled")
            model_menu.set(MODEL_HINT_LOCKED)
            _set_status(message, COLOR_CRIMSON)
            _refresh_model_test_button()
            _refresh_save_state()
            return
        gemini_state.models_discovered(models)
        model_menu.configure(
            values=[MODEL_HINT_SELECT] + [label for label, _mid in gemini_state.choices],
            state="normal",
        )
        model_menu.set(
            _label_for_model(gemini_state.selected) if gemini_state.selected
            else MODEL_HINT_SELECT)
        _set_status(message, COLOR_EMERALD)
        _refresh_model_test_button()
        _refresh_save_state()

    def _on_test():
        values = _collect()
        if not values['provider']:
            _set_status("Select a provider before testing.", COLOR_CRIMSON)
            return
        api_key = _resolve_test_key(values)
        if not api_key:
            _set_status("An API key is required to test (type one, or save it first).",
                        COLOR_CRIMSON)
            return
        if values['provider'] != 'gemini' and not values['model']:
            _set_status("A model ID is required to test.", COLOR_CRIMSON)
            return
        if test_state['busy']:
            return
        _busy_start()
        _set_status("Contacting the AI service…", COLOR_TEXT_SECONDARY)
        if values['provider'] == 'gemini':
            threading.Thread(target=_run_gemini_discovery,
                             args=(values, api_key), daemon=True).start()
            return
        threading.Thread(target=_run_test, args=(values,), daemon=True).start()

    def _run_model_test(values, api_key, model_id):
        ok, message = deck.agent.test_model(
            model_id,
            api_key=api_key,
            base_url=values['base_url'],
            provider='gemini',
        )
        modal.after(0, lambda: _finish_model_test(ok, message))

    def _finish_model_test(ok, message):
        _busy_end()
        if _current_provider_id() != 'gemini':
            return
        gemini_state.model_verified(ok)
        _set_status(message, COLOR_EMERALD if ok else COLOR_CRIMSON)
        _refresh_model_test_button()
        _refresh_save_state()

    def _on_test_model():
        if _current_provider_id() != 'gemini':
            return
        model_id = gemini_state.selected
        if not model_id:
            _set_status("Select a Gemini model before testing.", COLOR_CRIMSON)
            return
        values = _collect()
        api_key = _resolve_test_key(values)
        if not api_key:
            _set_status("An API key is required to test (type one, or save it first).",
                        COLOR_CRIMSON)
            return
        if test_state['busy']:
            return
        test_state['busy'] = True
        btn_model_test.configure(state="disabled")
        model_menu.configure(state="disabled")
        _set_status(f"Testing {model_id}: this makes a generation request and may consume API quota…",
                    COLOR_TEXT_SECONDARY)
        threading.Thread(target=_run_model_test,
                         args=(values, api_key, model_id), daemon=True).start()

    def _selected_language():
        return next(
            (key for key, label in LANGUAGE_LABELS.items() if label == language_menu.get()),
            'auto',
        )

    def _on_save():
        if _current_provider_id() == 'gemini':
            reason = gemini_state.save_blocked_reason()
            if reason:
                _set_status(reason, COLOR_CRIMSON)
                return
        values = _collect()
        ok, message = apply_settings(
            deck.config, store,
            values['provider'], values['model'],
            values['base_url'], values['api_key'],
        )
        if not ok:
            lbl_status.configure(text=message, text_color=COLOR_CRIMSON)
            return
        deck.config['language'] = _selected_language()
        deck.agent.language = deck.config['language']
        try:
            save_config(deck.config)
        except Exception:
            pass
        deck.agent.reconfigure(
            base_url=values['base_url'],
            model=values['model'],
            provider=values['provider'],
        )
        modal.after(80, modal.destroy)
        if initial:
            deck.speaker.speak_async("Connection saved, Master. All systems online. Time to wake up.")
            jars = os.path.join(DATA_DIR, 'app_catalog.json')
            disk_index = os.path.join(DATA_DIR, 'full_disk_apps.json')
            if not os.path.exists(jars) and not os.path.exists(disk_index):
                deck.speaker.speak_async(
                    "By the way: I can map every app installed on this machine. "
                    "Use \"Scan my apps\" in the settings whenever you like."
                )
        else:
            deck.speaker.speak_async("Settings saved, Master.")

    def _open_scan_apps():
        modal.destroy()
        deck.after(150, deck._open_app_scan_modal)

    btn_row = ctk.CTkFrame(modal, fg_color="transparent")
    btn_row.pack(pady=(8, 4))

    btn_save = ctk.CTkButton(
        btn_row,
        text="✔ Save & Start" if initial else "✔ Save",
        font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        fg_color="#0066FF",
        hover_color="#0052CC",
        text_color=COLOR_TEXT_PRIMARY,
        height=36,
        width=170,
        corner_radius=8,
        command=_on_save,
    )
    btn_save.pack(side="left", padx=(0, 10))

    btn_test = ctk.CTkButton(
        btn_row,
        text="⑂ Test connection",
        font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        fg_color="#103652",
        hover_color="#174E76",
        text_color=COLOR_CYAN,
        height=36,
        width=180,
        corner_radius=8,
        command=_on_test,
    )
    btn_test.pack(side="left")

    btn_scan = ctk.CTkButton(
        btn_row,
        text="📱 Scan my apps",
        font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        fg_color="#292E38",
        hover_color="#343B48",
        text_color=COLOR_CYAN,
        height=36,
        width=150,
        corner_radius=8,
        command=_open_scan_apps,
    )
    btn_scan.pack(side="left", padx=(10, 0))

    _show_model_widget()
    _reset_model_menu()
    _refresh_save_state()

    modal.protocol("WM_DELETE_WINDOW", lambda: modal.destroy())
