"""Controls row: mic diagnostics, settings, avatar placement, mic mute,
speaker output selection, and voice test."""

import customtkinter as ctk

from jarvis.config import save_config
from jarvis.voice import ButlerSpeaker
from jarvis.ui.theme import COLOR_CYAN, COLOR_EMERALD, COLOR_TEXT_PRIMARY, COLOR_TEXT_SECONDARY


class MenuBar(ctk.CTkFrame):
    """A single calm, consistent row for the four primary controls."""

    def __init__(self, master, deck):
        super().__init__(master, fg_color="transparent")
        self.deck = deck
        ctrl_box = self
        ctrl_box.pack(fill="x", padx=24, pady=(0, 7))

        self.btn_mic_diagnostic = ctk.CTkButton(
            ctrl_box,
            text="Test mic hardware",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color="#292E38",
            hover_color="#343B48",
            text_color=COLOR_CYAN,
            border_width=0,
            width=155,
            height=34,
            corner_radius=12,
            command=deck._open_mic_diagnostic_modal
        )
        self.btn_mic_diagnostic.pack(side="left", padx=(0, 8))

        self.btn_settings = ctk.CTkButton(
            ctrl_box,
            text="⚙ Settings",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color="#292E38",
            hover_color="#343B48",
            text_color=COLOR_TEXT_SECONDARY,
            border_width=0,
            width=120,
            height=34,
            corner_radius=12,
            command=lambda: deck._open_settings_modal(initial=False)
        )
        self.btn_settings.pack(side="left")

        self.avatar_placement_menu = ctk.CTkOptionMenu(
            ctrl_box,
            values=["Center panel", "Floating window"],
            command=deck._set_avatar_placement,
            width=170,
            height=34,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#292E38",
            button_color="#343B48",
            button_hover_color="#414A59",
            text_color=COLOR_TEXT_PRIMARY,
            corner_radius=12,
        )
        self.avatar_placement_menu.set("Center panel")
        self.avatar_placement_menu.pack(side="left", padx=8)

        self.btn_mic_mute = ctk.CTkButton(
            ctrl_box,
            text="Mic off" if deck.voice_daemon.is_muted else "Mic on",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color="#3A3030" if deck.voice_daemon.is_muted else "#285E68",
            hover_color="#514040" if deck.voice_daemon.is_muted else "#347783",
            text_color="#FFD39A" if deck.voice_daemon.is_muted else "#E6FBFF",
            border_width=0,
            width=120,
            height=34,
            corner_radius=12,
            command=self._toggle_mic_mute
        )
        self.btn_mic_mute.pack(side="left", padx=8)

        out_devices = ButlerSpeaker.get_output_devices()
        self._speaker_options = ["Windows Default"] + [
            d['name'] for d in out_devices
        ]
        saved_spk = deck.config.get('speaker_device_name') or "Windows Default"
        if saved_spk not in self._speaker_options:
            for opt in self._speaker_options:
                if saved_spk.lower() in opt.lower() or opt.lower() in saved_spk.lower():
                    saved_spk = opt
                    break
            else:
                saved_spk = "Windows Default"
        deck.speaker.set_output_device(saved_spk)

        self.speaker_output_menu = ctk.CTkOptionMenu(
            ctrl_box,
            values=self._speaker_options,
            command=self._on_speaker_output_change,
            width=225,
            height=34,
            font=ctk.CTkFont(family="Segoe UI", size=11),
            fg_color="#292E38",
            button_color="#343B48",
            button_hover_color="#414A59",
            text_color=COLOR_CYAN,
            corner_radius=12,
        )
        self.speaker_output_menu.set(saved_spk)
        self.speaker_output_menu.pack(side="left", padx=8)

        self.btn_test_voice = ctk.CTkButton(
            ctrl_box,
            text="🔊 Test voice",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color="#292E38",
            hover_color="#343B48",
            text_color=COLOR_EMERALD,
            border_width=0,
            width=125,
            height=34,
            corner_radius=12,
            command=self._refresh_and_test_voice
        )
        self.btn_test_voice.pack(side="left", padx=8)

    def _on_speaker_output_change(self, selected_name):
        self.deck.speaker.set_output_device(selected_name)
        self.deck.config['speaker_device_name'] = selected_name
        self.deck.config['speaker_device_index'] = self.deck.speaker.output_device_index
        save_config(self.deck.config)
        self.deck.speaker.speak_async("Audio output switched, Master.")

    def _refresh_and_test_voice(self):
        out_devices = ButlerSpeaker.get_output_devices()
        self._speaker_options = ["Windows Default"] + [
            d['name'] for d in out_devices
        ]
        try:
            self.speaker_output_menu.configure(values=self._speaker_options)
        except Exception:
            pass
        self.deck.speaker.speak_async("My voice is online and crystal clear, Master.")

    def _toggle_mic_mute(self):
        muted = not self.deck.voice_daemon.is_muted
        self.deck.voice_daemon.set_muted(muted)
        self.deck.config['mic_muted'] = muted
        save_config(self.deck.config)
        self.btn_mic_mute.configure(
            text="Mic off" if muted else "Mic on",
            fg_color="#3A3030" if muted else "#285E68",
            hover_color="#514040" if muted else "#347783",
            text_color="#FFD39A" if muted else "#E6FBFF",
        )
