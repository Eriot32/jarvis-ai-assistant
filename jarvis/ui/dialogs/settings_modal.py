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
from jarvis.ui.theme import (
    COLOR_CANVAS,
    COLOR_CRIMSON,
    COLOR_CYAN,
    COLOR_EMERALD,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)

PROVIDER_LABELS = {
    'openai': 'OpenAI',
    'gemini': 'Google Gemini',
    'anthropic': 'Anthropic Claude',
    'groq': 'Groq',
    'openrouter': 'OpenRouter',
}
NOT_CONFIGURED = '— not configured —'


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
            "Pick an AI provider, then add your model ID and API key.\n"
            "The key is stored in Windows Credential Manager — never in config.json."
        ),
        font=ctk.CTkFont(family="Segoe UI", size=11),
        text_color=COLOR_TEXT_SECONDARY,
        justify="center",
    )
    sub.pack(padx=30, pady=(0, 12))

    def _field(label_text, entry_widget):
        box = ctk.CTkFrame(modal, fg_color="transparent")
        box.pack(fill="x", padx=34, pady=4)
        lbl = ctk.CTkLabel(
            box, text=label_text, width=110, anchor="w",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_PRIMARY,
        )
        lbl.pack(side="left")
        entry_widget.pack(side="left", padx=6)
        return entry_widget

    def _make_entry(placeholder, show="", width=310):
        return ctk.CTkEntry(
            modal,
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
        command=lambda _label: _refresh_key_placeholder(_current_provider_id()),
        font=ctk.CTkFont(family="Segoe UI", size=12),
        fg_color="#292E38",
        button_color="#343B48",
        button_hover_color="#3E4654",
        text_color=COLOR_TEXT_PRIMARY,
    )
    saved_provider = (deck.config.get('provider') or '').strip().lower()
    if saved_provider in PROVIDER_LABELS:
        provider_menu.set(PROVIDER_LABELS[saved_provider])

    entry_model = _make_entry('model-id')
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
    _field("Model", entry_model)
    _field("API key", entry_key)
    _field("Endpoint", entry_url)
    _field("Language", language_menu)

    if deck.config.get('base_url'):
        entry_url.insert(0, deck.config['base_url'])
    if deck.config.get('model'):
        entry_model.insert(0, deck.config['model'])

    def _current_provider_id():
        return next(
            (pid for pid, label in PROVIDER_LABELS.items()
             if provider_menu.get() == label),
            ''
        )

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
        return {
            'provider': _current_provider_id(),
            'model': entry_model.get().strip(),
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

    def _run_test(values):
        entry_key.configure(state="disabled")
        btn_test.configure(state="disabled", text="⏳ Testing…")
        modal.after(0, lambda: lbl_status.configure(
            text="Contacting the AI service…", text_color=COLOR_TEXT_SECONDARY))
        ok, message = deck.agent.test_connection(
            api_key=_resolve_test_key(values),
            base_url=values['base_url'],
            model=values['model'],
            provider=values['provider'],
        )
        color = COLOR_EMERALD if ok else COLOR_CRIMSON
        modal.after(0, lambda: lbl_status.configure(text=message, text_color=color))
        entry_key.configure(state="normal")
        btn_test.configure(state="normal", text="⑂ Test connection")
        test_state['busy'] = False

    def _on_test():
        values = _collect()
        if not values['provider']:
            lbl_status.configure(text="Select a provider before testing.",
                                 text_color=COLOR_CRIMSON)
            return
        if not values['model']:
            lbl_status.configure(text="A model ID is required to test.",
                                 text_color=COLOR_CRIMSON)
            return
        if not _resolve_test_key(values):
            lbl_status.configure(text="An API key is required to test (type one, or save it first).",
                                 text_color=COLOR_CRIMSON)
            return
        if test_state['busy']:
            return
        test_state['busy'] = True
        threading.Thread(target=_run_test, args=(values,), daemon=True).start()

    def _selected_language():
        return next(
            (key for key, label in LANGUAGE_LABELS.items() if label == language_menu.get()),
            'auto',
        )

    def _on_save():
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

    modal.protocol("WM_DELETE_WINDOW", lambda: modal.destroy())
