"""
J.A.R.V.I.S. Executive Interface
=================================
Polished, dark-themed command deck for Master.
Includes real-time hardware diagnostics, interactive mic calibration/testing menu,
push-to-talk, dynamic audio waveform meter, and synchronized voice synthesis.
"""

import os
import sys
import queue
import threading
import time
import math
import logging
import tkinter as tk
from pathlib import Path
import customtkinter as ctk
import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageChops, ImageFilter, ImageTk


class _ExpectedVideoScaleNotice(logging.Filter):
    """Hide the repetitive size notice for our intentional half-size video decode."""
    def filter(self, record):
        return "The frame size for reading" not in record.getMessage()


logging.getLogger("imageio_ffmpeg").addFilter(_ExpectedVideoScaleNotice())

from jarvis.config import load_config, save_config, DATA_DIR
from jarvis.agent import JarvisAgent
from jarvis.agent_controller import AgentController, TaskSequence
from jarvis.voice import ButlerSpeaker, MicrophoneManager, JarvisVoiceDaemon

# Executive Theme Palette
COLOR_CANVAS = "#12141A"
COLOR_PANEL = "#1A1D24"
COLOR_CARD = "#1C1F26"
COLOR_CYAN = "#82DFF0"
COLOR_AMBER = "#FFB300"
COLOR_EMERALD = "#00FF9D"
COLOR_CRIMSON = "#FF2E63"
COLOR_TEXT_PRIMARY = "#EDF2F7"
COLOR_TEXT_SECONDARY = "#A0A8B5"
COLOR_BORDER = "#26354D"  # reserved for focused/selected states only


class JarvisExecutiveDeck(ctk.CTk):
    """The central control console for J.A.R.V.I.S."""

    def __init__(self):
        super().__init__()

        self.config = load_config()

        # Window Geometry & Identity
        self.title("J.A.R.V.I.S. — Executive Terminal")
        self.minsize(900, 700)
        self.configure(fg_color=COLOR_CANVAS)

        # Center Window on Primary Screen
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        win_w, win_h = 1120, 790
        pos_x = max(30, (screen_w - win_w) // 2)
        pos_y = max(30, (screen_h - win_h) // 2)
        self.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")

        # Core Components
        self.agent = JarvisAgent(
            api_key=self.config['api_key'],
            base_url=self.config['base_url'],
            model=self.config.get('model', 'openrouter/openai/gpt-4o-mini')
        )
        self.speaker = ButlerSpeaker(
            rate=self.config.get('voice_rate', 1),
            volume=self.config.get('voice_volume', 100),
            on_speech_state=self._on_speech_state_change,
            output_device_index=self.config.get('speaker_device_index'),
            output_device_name=self.config.get('speaker_device_name'),
        )
        self.mic_manager = MicrophoneManager(
            device_index=self.config.get('mic_device_index'),
            stt_languages=self.config.get('stt_languages'),
        )
        self.voice_daemon = JarvisVoiceDaemon(
            mic_manager=self.mic_manager,
            speaker=self.speaker,
            on_wake=self._on_wake_invoked,
            on_command=self._on_voice_command,
            on_status=self._on_status_change,
            on_meter=self._on_audio_meter,
            muted=self.config.get('mic_muted', False),
            wake_words=self.config.get('wake_words'),
        )

        self._is_busy = False
        self._test_mic_thread = None
        # Agent mode plumbing: one controller, a monotonic task sequence for
        # stale-result rejection, and the cancel event of the current task.
        self.agent_controller = AgentController(self.agent)
        self.task_sequence = TaskSequence()
        self._agent_cancel = None
        self._avatar_stop = threading.Event()
        self._avatar_mode_lock = threading.Lock()
        self._avatar_mode = "idle"
        self._avatar_frames = queue.Queue(maxsize=1)
        self._last_visualizer_update = 0.0
        self._visualizer_update_lock = threading.Lock()
        self._center_avatar_image = None
        self._floating_avatar_image = None
        self._avatar_drag_origin = None
        self.avatar_window = None

        # Build Console Sections
        self._create_header_bar()
        self._create_menu_bar()
        self._create_command_bar()
        self.workspace_panel = ctk.CTkFrame(self, fg_color="transparent")
        self.workspace_panel.pack(fill="both", expand=True, padx=26, pady=(2, 6))
        self._create_avatar_panel()
        self._create_dialogue_archive()

        # Initial Welcome
        self._append_entry("JARVIS", "Hi, Master. I’m here and ready whenever you are.", is_assistant=True)

        # Force Foreground Realization
        self._force_reveal()
        self.after(150, self._force_reveal)

        # Start Voice Daemon in Background
        self._start_avatar_animation()
        self.voice_daemon.start()

        # First run without AI credentials: walk the user through setup
        # immediately instead of starting a service that cannot think.
        if not self.agent.configured:
            self.after(400, lambda: self._open_settings_modal(initial=True))

        # Introductory Voice Chime
        if self.agent.configured:
            self.speaker.speak_async("Everything is ready, Master. I’m here for you.")
        else:
            self.speaker.speak_async("Welcome, Master. One moment: I need your AI service details to wake up fully.")

    def _force_reveal(self):
        """Guarantees the window is deiconified, elevated to the foreground, and focused."""
        try:
            self.deiconify()
            self.update_idletasks()
            self.lift()
            self.attributes('-topmost', True)
            self.after(200, lambda: self.attributes('-topmost', False))
            self.focus_force()
        except Exception as e:
            print(f"[Jarvis Window Reveal] Notice: {e}")

    # ============================================================
    # INTERFACE BUILDERS
    # ============================================================

    def _create_header_bar(self):
        header = ctk.CTkFrame(self, fg_color=COLOR_PANEL, corner_radius=18, border_width=0)
        header.pack(fill="x", padx=24, pady=(14, 4))

        # Brand Monogram
        title_box = ctk.CTkFrame(header, fg_color="transparent")
        title_box.pack(side="left", padx=18, pady=(9, 8))

        lbl_monogram = ctk.CTkLabel(
            title_box,
            text="✦  J.A.R.V.I.S.",
            font=ctk.CTkFont(family="Segoe UI", size=23, weight="bold"),
            text_color=COLOR_CYAN
        )
        lbl_monogram.pack(anchor="w")

        lbl_descriptor = ctk.CTkLabel(
            title_box,
            text="Your personal AI companion  ·  Calm, capable, always here",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=COLOR_TEXT_SECONDARY
        )
        lbl_descriptor.pack(anchor="w")

    def _create_menu_bar(self):
        """A single calm, consistent row for the four primary controls."""
        ctrl_box = ctk.CTkFrame(self, fg_color="transparent")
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
            command=self._open_mic_diagnostic_modal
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
            command=lambda: self._open_settings_modal(initial=False)
        )
        self.btn_settings.pack(side="left")

        self.avatar_placement_menu = ctk.CTkOptionMenu(
            ctrl_box,
            values=["Center panel", "Floating window"],
            command=self._set_avatar_placement,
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
            text="Mic off" if self.voice_daemon.is_muted else "Mic on",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            fg_color="#3A3030" if self.voice_daemon.is_muted else "#285E68",
            hover_color="#514040" if self.voice_daemon.is_muted else "#347783",
            text_color="#FFD39A" if self.voice_daemon.is_muted else "#E6FBFF",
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
        saved_spk = self.config.get('speaker_device_name') or "Windows Default"
        if saved_spk not in self._speaker_options:
            for opt in self._speaker_options:
                if saved_spk.lower() in opt.lower() or opt.lower() in saved_spk.lower():
                    saved_spk = opt
                    break
            else:
                saved_spk = "Windows Default"
        self.speaker.set_output_device(saved_spk)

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
        self.speaker.set_output_device(selected_name)
        self.config['speaker_device_name'] = selected_name
        self.config['speaker_device_index'] = self.speaker.output_device_index
        save_config(self.config)
        self.speaker.speak_async("Audio output switched, Master.")

    def _refresh_and_test_voice(self):
        out_devices = ButlerSpeaker.get_output_devices()
        self._speaker_options = ["Windows Default"] + [
            d['name'] for d in out_devices
        ]
        try:
            self.speaker_output_menu.configure(values=self._speaker_options)
        except Exception:
            pass
        self.speaker.speak_async("My voice is online and crystal clear, Master.")

    def _toggle_mic_mute(self):
        muted = not self.voice_daemon.is_muted
        self.voice_daemon.set_muted(muted)
        self.config['mic_muted'] = muted
        save_config(self.config)
        self.btn_mic_mute.configure(
            text="Mic off" if muted else "Mic on",
            fg_color="#3A3030" if muted else "#285E68",
            hover_color="#514040" if muted else "#347783",
            text_color="#FFD39A" if muted else "#E6FBFF",
        )

    # ============================================================
    # SETTINGS / AI CREDENTIALS MODAL
    # ============================================================

    def _open_settings_modal(self, initial=False):
        """Endpoint + key + model setup. Used on first run and via the gear button.

        Credentials live only in data/config.json inside the app folder; the
        agent activates only after a successful connection test.
        """
        modal = ctk.CTkToplevel(self)
        modal.title("J.A.R.V.I.S. — AI Service Settings")
        modal.geometry("560x520")
        modal.configure(fg_color=COLOR_CANVAS)
        modal.grab_set()
        modal.focus_set()

        header = ctk.CTkLabel(
            modal,
            text="⚙ Boot configuration" if initial else "⚙ AI Service Settings",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=COLOR_CYAN,
        )
        header.pack(pady=(18, 2))

        sub = ctk.CTkLabel(
            modal,
            text=(
                "Point Jarvis at any OpenAI-compatible service.\n"
                "Example endpoint: https://api.openai.com/v1 (or your local server, e.g. http://127.0.0.1:1234/v1)"
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=COLOR_TEXT_SECONDARY,
            justify="center",
        )
        sub.pack(padx=30, pady=(0, 12))

        def _field(label_text, initial_text, placeholder, show=None):
            box = ctk.CTkFrame(modal, fg_color="transparent")
            box.pack(fill="x", padx=34, pady=4)
            lbl = ctk.CTkLabel(
                box, text=label_text, width=110, anchor="w",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                text_color=COLOR_TEXT_PRIMARY,
            )
            lbl.pack(side="left")
            entry = ctk.CTkEntry(
                box,
                width=310,
                placeholder_text=placeholder,
                show="•" if show else "",
                font=ctk.CTkFont(family="Segoe UI", size=12),
                fg_color="#292E38",
                border_color="#343B48",
                text_color=COLOR_TEXT_PRIMARY,
            )
            if initial_text:
                entry.insert(0, initial_text)
            entry.pack(side="left", padx=6)
            return entry

        entry_url = _field(
            "Endpoint", self.config.get('base_url', ''), 'https://api.openai.com/v1'
        )
        entry_key = _field(
            "API key", self.config.get('api_key', ''),
            self.config.get('api_key', '') or 'sk-...', show=True
        )
        entry_model = _field(
            "Model", self.config.get('model', ''), 'model-name'
        )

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
                'base_url': entry_url.get().strip(),
                'api_key': entry_key.get().strip(),
                'model': entry_model.get().strip() or self.config.get('model', ''),
            }

        test_state = {'busy': False}

        def _run_test():
            values = _collect()
            entry_key.configure(state="disabled")
            btn_test.configure(state="disabled", text="⏳ Testing…")
            modal.after(0, lambda: lbl_status.configure(text="Contacting the AI service…", text_color=COLOR_TEXT_SECONDARY))
            ok, message = self.agent.test_connection(
                api_key=values['api_key'],
                base_url=values['base_url'],
                model=values['model'],
            )
            color = COLOR_EMERALD if ok else COLOR_CRIMSON
            modal.after(0, lambda: lbl_status.configure(text=message, text_color=color))
            entry_key.configure(state="normal")
            btn_test.configure(state="normal", text="⑂ Test connection")
            test_state['busy'] = False

        def _on_test():
            values = _collect()
            if not values['base_url'] or not values['api_key']:
                lbl_status.configure(
                    text="An endpoint URL and API key are both required before testing.",
                    text_color=COLOR_CRIMSON,
                )
                return
            if test_state['busy']:
                return
            test_state['busy'] = True
            threading.Thread(target=_run_test, daemon=True).start()

        def _on_save():
            values = _collect()
            if not values['base_url'] or not values['api_key']:
                lbl_status.configure(
                    text="Endpoint URL and API key are required to save.",
                    text_color=COLOR_CRIMSON,
                )
                return
            self.config['base_url'] = values['base_url']
            self.config['api_key'] = values['api_key']
            self.config['model'] = values['model']
            save_config(self.config)
            self.agent.reconfigure(
                values['api_key'], values['base_url'], values['model']
            )
            modal.after(80, modal.destroy)
            if initial:
                self.speaker.speak_async("Connection saved, Master. All systems online. Time to wake up.")
                jars = os.path.join(DATA_DIR, 'app_catalog.json')
                disk_index = os.path.join(DATA_DIR, 'full_disk_apps.json')
                if not os.path.exists(jars) and not os.path.exists(disk_index):
                    self.speaker.speak_async(
                        "By the way: I can map every app installed on this machine. "
                        "Use \"Scan my apps\" in the settings whenever you like."
                    )
            else:
                self.speaker.speak_async("Settings saved, Master.")

        def _open_scan_apps():
            modal.destroy()
            self.after(150, self._open_app_scan_modal)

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

    def _open_app_scan_modal(self):
        """Background app-catalog scan with live progress and cancel.

        Fast scan takes seconds; the optional deep pass walks Program Files
        with a hard time/app budget and can be cancelled at any time.
        Results land in editable files inside data/.
        """
        from jarvis import app_index

        modal = ctk.CTkToplevel(self)
        modal.title("J.A.R.V.I.S. — Scan Installed Apps")
        modal.geometry("480x360")
        modal.configure(fg_color=COLOR_CANVAS)
        modal.grab_set()
        modal.focus_set()

        header = ctk.CTkLabel(
            modal,
            text="📱 App catalog",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=COLOR_CYAN,
        )
        header.pack(pady=(20, 4))

        sub = ctk.CTkLabel(
            modal,
            text=(
                "Builds the index that lets me open YOUR installed apps by name.\n"
                "Fast scan: Start Menu + registry + common paths (a few seconds).\n"
                "Deep pass: walks Program Files folders too (bounded, cancellable)."
            ),
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=COLOR_TEXT_SECONDARY,
            justify="center",
        )
        sub.pack(padx=28, pady=(0, 10))

        deep_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            modal,
            text="Include deep disk pass",
            variable=deep_var,
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_PRIMARY,
        ).pack(pady=(0, 8))

        lbl_status = ctk.CTkLabel(
            modal,
            text="Ready. Scanning never writes outside the app's data folder.",
            font=ctk.CTkFont(family="Segoe UI", size=11),
            text_color=COLOR_TEXT_SECONDARY,
            wraplength=420,
        )
        lbl_status.pack(pady=(0, 8))

        cancel_event = threading.Event()
        state = {'running': False}

        def _set_buttons(running):
            btn_start.configure(state="disabled" if running else "normal")
            btn_cancel.configure(state="normal" if running else "disabled")

        def _run_job():
            deep = deep_var.get()
            deep_text = ' including deep disk pass' if deep else ''
            try:
                modal.after(
                    0, lambda: lbl_status.configure(
                        text=f'Scanning installed apps{deep_text}...', text_color=COLOR_CYAN))
            except Exception:
                pass

            def progress(text):
                try:
                    modal.after(0, lambda: lbl_status.configure(text=text))
                except Exception:
                    pass

            try:
                summary = app_index.run_scan(
                    deep=deep, cancel=cancel_event, progress=progress)
                modal.after(0, lambda: (lbl_status.configure(
                    text=summary, text_color=COLOR_EMERALD), _set_buttons(False)))
            except Exception as exc:
                text = f'Scan failed: {exc}'
                modal.after(0, lambda: (lbl_status.configure(
                    text=text, text_color=COLOR_CRIMSON), _set_buttons(False)))
            finally:
                state['running'] = False
                self.speaker.speak_async("App catalog updated, Master.")

        def _on_start():
            if state['running']:
                return
            state['running'] = True
            cancel_event.clear()
            _set_buttons(True)
            threading.Thread(target=_run_job, daemon=True).start()

        def _on_cancel():
            if state['running']:
                cancel_event.set()
                lbl_status.configure(text="Cancelling...", text_color=COLOR_TEXT_SECONDARY)

        btn_row = ctk.CTkFrame(modal, fg_color="transparent")
        btn_row.pack(pady=(6, 4))
        btn_start = ctk.CTkButton(
            btn_row,
            text="▶ Start scan",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#0066FF",
            hover_color="#0052CC",
            text_color=COLOR_TEXT_PRIMARY,
            height=36,
            width=150,
            corner_radius=8,
            command=_on_start,
        )
        btn_start.pack(side="left", padx=(0, 10))
        btn_cancel = ctk.CTkButton(
            btn_row,
            text="✖ Cancel",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            fg_color="#3A3030",
            hover_color="#514040",
            text_color="#FFD39A",
            height=36,
            width=130,
            corner_radius=8,
            state="disabled",
            command=_on_cancel,
        )
        btn_cancel.pack(side="left")

        def _on_close():
            cancel_event.set()
            modal.destroy()

        modal.protocol("WM_DELETE_WINDOW", _on_close)
        lbl_path = ctk.CTkLabel(
            modal,
            text=f"Catalog files: {app_index.CATALOG_PATH}",
            font=ctk.CTkFont(family="Segoe UI", size=10),
            text_color=COLOR_TEXT_SECONDARY,
        )
        lbl_path.pack(side="bottom", pady=(0, 10))
        lbl_path.configure(wraplength=440)


    def _create_dialogue_archive(self):
        self.chat_viewport = ctk.CTkScrollableFrame(
            self.workspace_panel,
            fg_color="transparent",
            corner_radius=14,
            border_width=0
        )
        self.chat_viewport.configure(height=180)
        self.chat_viewport.pack(side="top", fill="both", expand=True, padx=2, pady=(0, 2))

    def _create_avatar_panel(self):
        """Show the user's portrait character above the conversation."""
        panel = ctk.CTkFrame(
            self.workspace_panel, fg_color="transparent", height=290,
            corner_radius=22, border_width=0
        )
        self.avatar_panel = panel
        panel.pack(side="top", fill="x", expand=False, padx=2, pady=(0, 4))
        panel.pack_propagate(False)

        self.avatar_title_label = ctk.CTkLabel(
            panel, text="J.A.R.V.I.S.  ·  HERE WITH YOU", anchor="center",
            font=ctk.CTkFont(family="Segoe UI", size=10, weight="bold"),
            text_color="#929AA8"
        )
        self.avatar_title_label.pack(side="top", pady=(11, 0))

        self.avatar_frame_label = tk.Label(
            panel,
            text="Loading your companion…",
            bg=COLOR_CANVAS,
            bd=0,
            highlightthickness=0,
            anchor="center",
        )
        self.avatar_frame_label.pack(fill="both", expand=True, padx=10, pady=(0, 0))

        audio_row = ctk.CTkFrame(panel, fg_color="transparent")
        audio_row.pack(fill="x", padx=12, pady=(0, 11))
        self.status_badge = ctk.CTkLabel(
            audio_row, text="● LISTENING", font=ctk.CTkFont(size=10, weight="bold"),
            text_color="#9ABFB9", fg_color="transparent", corner_radius=8,
            padx=7, pady=3
        )
        self.status_badge.pack(side="left", padx=(4, 10))
        self.audio_visualizer = tk.Canvas(
            audio_row, width=260, height=28, bg=COLOR_CANVAS,
            bd=0, highlightthickness=0
        )
        self.audio_visualizer.pack(side="left", fill="x", expand=True)
        self._visualizer_level = 0.0
        self._visualizer_phase = 0
        self._draw_audio_visualizer()
        panel.bind("<Configure>", self._on_center_avatar_resize)
        self.floating_avatar_label = None

    def _set_avatar_placement(self, placement):
        if placement == "Floating window":
            self.avatar_panel.pack_forget()
            if self.avatar_window is None or not self.avatar_window.winfo_exists():
                self.avatar_window = tk.Toplevel(self)
                self.avatar_window.title("J.A.R.V.I.S. Character")
                self.avatar_window.geometry("360x640")
                self.avatar_window.minsize(180, 320)
                self.avatar_window.resizable(True, True)
                self.avatar_window.overrideredirect(True)
                self.avatar_window.attributes("-topmost", True)
                self._avatar_transparency_key = "#010203"
                self.avatar_window.configure(bg=self._avatar_transparency_key)
                try:
                    self.avatar_window.wm_attributes(
                        "-transparentcolor", self._avatar_transparency_key
                    )
                except tk.TclError as exc:
                    print(f"[Jarvis Avatar] Transparent window unavailable: {exc}")
                self.floating_avatar_label = tk.Label(
                    self.avatar_window,
                    text="",
                    bd=0,
                    bg=self._avatar_transparency_key,
                    highlightthickness=0,
                    anchor="center",
                )
                self.floating_avatar_label.pack(fill="both", expand=True)
                self.floating_avatar_label.bind("<ButtonPress-1>", self._begin_avatar_drag)
                self.floating_avatar_label.bind("<B1-Motion>", self._move_or_resize_avatar)
                self.floating_avatar_label.bind("<MouseWheel>", self._resize_avatar_with_wheel)
                self.avatar_window.bind("<Configure>", self._on_avatar_window_resize)
                self.avatar_window.protocol("WM_DELETE_WINDOW", self._restore_center_avatar)
            return

        self._restore_center_avatar()

    def _restore_center_avatar(self):
        if self.avatar_window is not None:
            try:
                self.avatar_window.destroy()
            except Exception:
                pass
        self.avatar_window = None
        self.floating_avatar_label = None
        self._floating_avatar_image = None
        before_widget = getattr(self.chat_viewport, "_parent_frame", self.chat_viewport)
        try:
            self.avatar_panel.pack(
                side="top", fill="x", expand=False, before=before_widget,
                padx=2, pady=(0, 4)
            )
        except Exception:
            self.chat_viewport.pack_forget()
            self.avatar_panel.pack(side="top", fill="x", expand=False, padx=2, pady=(0, 4))
            self.chat_viewport.pack(side="top", fill="both", expand=True, padx=2, pady=(0, 2))
        self.after(20, self._render_center_avatar)
        self.after(20, self._draw_audio_visualizer)
        if hasattr(self, "avatar_placement_menu"):
            self.avatar_placement_menu.set("Center panel")

    def _begin_avatar_drag(self, event):
        if self.avatar_window is None:
            return
        width = self.avatar_window.winfo_width()
        height = self.avatar_window.winfo_height()
        resize_corner = event.x >= width - 28 and event.y >= height - 28
        self._avatar_drag_origin = (
            event.x_root, event.y_root,
            self.avatar_window.winfo_x(), self.avatar_window.winfo_y(),
            width, height, resize_corner,
        )

    def _move_or_resize_avatar(self, event):
        if self.avatar_window is None or self._avatar_drag_origin is None:
            return
        start_x, start_y, win_x, win_y, width, height, resizing = self._avatar_drag_origin
        delta_x, delta_y = event.x_root - start_x, event.y_root - start_y
        if resizing:
            scale = max(0.5, 1 + max(delta_x / width, delta_y / height))
            new_width = max(180, int(width * scale))
            new_height = max(320, int(new_width * 16 / 9))
            self.avatar_window.geometry(
                f"{new_width}x{new_height}+{win_x}+{win_y}"
            )
        else:
            self.avatar_window.geometry(f"+{win_x + delta_x}+{win_y + delta_y}")

    def _resize_avatar_with_wheel(self, event):
        if self.avatar_window is None:
            return
        delta = 30 if event.delta > 0 else -30
        width = max(180, self.avatar_window.winfo_width() + delta)
        height = max(320, int(width * 16 / 9))
        self.avatar_window.geometry(f"{width}x{height}")

    def _on_avatar_window_resize(self, _event=None):
        if self.avatar_window is not None and self.floating_avatar_label is not None:
            self._render_floating_avatar()

    def _render_floating_avatar(self, source_frame=None):
        if self.avatar_window is None or self.floating_avatar_label is None:
            return
        source_frame = source_frame or getattr(self, "_latest_avatar_frame", None)
        if source_frame is None:
            return
        width = max(1, self.floating_avatar_label.winfo_width())
        height = max(1, self.floating_avatar_label.winfo_height())
        if width <= 1 or height <= 1:
            return
        # FFmpeg has already removed the black matte; keep the full-body RGBA frame
        # intact here so the floating window stays crisp and background-free.
        frame = source_frame.copy().convert("RGBA")
        frame.thumbnail((width, height), Image.Resampling.LANCZOS)
        self._floating_avatar_image = ImageTk.PhotoImage(frame, master=self.avatar_window)
        self.floating_avatar_label.configure(image=self._floating_avatar_image)

    @staticmethod
    def _make_face_avatar(source_frame, is_talking=False, phase=0):
        """Crop a circular face portrait for the lightweight main-panel view."""
        frame = source_frame.convert("RGBA")
        diameter = min(int(frame.width * 0.86), int(frame.height * 0.52))
        center_x = frame.width // 2
        center_y = int(frame.height * 0.31)
        left = max(0, min(frame.width - diameter, center_x - diameter // 2))
        top = max(0, min(frame.height - diameter, center_y - diameter // 2))
        frame = frame.crop((left, top, left + diameter, top + diameter))

        circle_mask = Image.new("L", (diameter, diameter), 0)
        ImageDraw.Draw(circle_mask).ellipse((1, 1, diameter - 2, diameter - 2), fill=255)
        frame.putalpha(ImageChops.multiply(frame.getchannel("A"), circle_mask))

        # Soft halo that pulses brightly when Jarvis is actively speaking.
        canvas = Image.new("RGBA", (diameter, diameter), (0, 0, 0, 0))
        glow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        glow_draw = ImageDraw.Draw(glow)
        if is_talking:
            pulse = 0.5 + 0.5 * abs(math.sin(phase * 0.35))
            glow_alpha = int(135 + 85 * pulse)
            ring_color = (0, 255, 185, int(190 + 60 * pulse))
            ring_width = max(2, diameter // 95)
            glow_color = (45, 235, 200, glow_alpha)
        else:
            glow_color = (63, 202, 224, 95)
            ring_color = (130, 223, 240, 115)
            ring_width = max(1, diameter // 180)
        glow_draw.ellipse((5, 5, diameter - 6, diameter - 6), fill=glow_color)
        glow = glow.filter(ImageFilter.GaussianBlur(max(5, diameter // 16)))
        canvas.alpha_composite(glow)
        canvas.alpha_composite(frame)
        ring = ImageDraw.Draw(canvas)
        inset = max(5, diameter // 48)
        ring.ellipse((inset, inset, diameter - inset - 1, diameter - inset - 1),
                     outline=ring_color, width=ring_width)
        return canvas

    def _on_center_avatar_resize(self, _event=None):
        self._render_center_avatar()

    def _render_center_avatar(self, source_frame=None):
        source_frame = source_frame or getattr(self, "_latest_avatar_frame", None)
        if source_frame is None or not self.avatar_frame_label.winfo_exists():
            return
        width = max(1, self.avatar_frame_label.winfo_width())
        height = max(1, self.avatar_frame_label.winfo_height())
        if width <= 1 or height <= 1:
            return
        is_talking = getattr(self, "_avatar_mode", "idle") == "talking"
        phase = getattr(self, "_visualizer_phase", 0)
        frame = self._make_face_avatar(source_frame, is_talking=is_talking, phase=phase)
        frame.thumbnail((width, height), Image.Resampling.LANCZOS)
        self._center_avatar_image = ImageTk.PhotoImage(frame, master=self.avatar_frame_label)
        self.avatar_frame_label.configure(image=self._center_avatar_image, text="")

    def _avatar_video_path(self, mode):
        filename = "while-talking-or-answering.mp4" if mode == "talking" else "while-silent.mp4"
        asset_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "vtuber-assets"
        return asset_dir / filename

    def _start_avatar_animation(self):
        threading.Thread(target=self._avatar_video_loop, daemon=True).start()
        self.after(50, self._poll_avatar_frame)
        self.after(100, self._sync_avatar_to_speech)

    def _queue_avatar_frame(self, frame, frame_size, mode):
        """Keep only the newest decoded frame; never queue UI work per frame."""
        item = (frame, frame_size, mode)
        try:
            self._avatar_frames.put_nowait(item)
        except queue.Full:
            try:
                self._avatar_frames.get_nowait()
            except queue.Empty:
                pass
            try:
                self._avatar_frames.put_nowait(item)
            except queue.Full:
                pass

    def _poll_avatar_frame(self):
        """Render at most one latest frame from the Tk main thread."""
        if self._avatar_stop.is_set():
            return
        try:
            frame, frame_size, mode = self._avatar_frames.get_nowait()
        except queue.Empty:
            pass
        else:
            self._display_avatar_frame(frame, frame_size, mode)
        self.after(50, self._poll_avatar_frame)

    def _sync_avatar_to_speech(self):
        if self._avatar_stop.is_set():
            return
        speaking = bool(self.speaker.is_speaking)
        mode = "talking" if speaking else "idle"
        self._set_avatar_mode(mode)
        if speaking:
            self._on_status_change("SPEAKING")
            pulse_level = 0.42 + 0.38 * abs(math.sin(self._visualizer_phase * 0.45))
            self._visualizer_level = pulse_level
            self._draw_audio_visualizer()
        self.after(90, self._sync_avatar_to_speech)

    def _on_speech_state_change(self, is_speaking):
        """Switch video clips immediately when the speech worker starts or finishes."""
        mode = "talking" if is_speaking else "idle"
        try:
            self.after(0, self._set_avatar_mode, mode)
            self.after(
                0,
                self._on_status_change,
                "SPEAKING" if is_speaking else ("MIC_MUTED" if self.voice_daemon.is_muted else "IDLE_LISTENING"),
            )
            if not is_speaking:
                self.after(0, self._update_audio_visualizer, 0.0)
        except Exception:
            pass

    def _set_avatar_mode(self, mode):
        with self._avatar_mode_lock:
            changed = (self._avatar_mode != mode)
            self._avatar_mode = mode
        if changed:
            while True:
                try:
                    self._avatar_frames.get_nowait()
                except queue.Empty:
                    break
            try:
                if hasattr(self, "avatar_title_label") and self.avatar_title_label.winfo_exists():
                    if mode == "talking":
                        self.avatar_title_label.configure(
                            text="J.A.R.V.I.S.  ·  SPEAKING TO MASTER",
                            text_color=COLOR_EMERALD,
                        )
                    else:
                        self.avatar_title_label.configure(
                            text="J.A.R.V.I.S.  ·  HERE WITH YOU",
                            text_color="#929AA8",
                        )
            except Exception:
                pass

    def _display_avatar_frame(self, frame_bytes, frame_size, mode):
        if self._avatar_stop.is_set():
            return
        with self._avatar_mode_lock:
            if mode != self._avatar_mode:
                return
        try:
            frame = Image.frombytes("RGBA", frame_size, frame_bytes)
            self._latest_avatar_frame = frame.copy()
            if self.avatar_panel.winfo_manager():
                self._render_center_avatar(frame)
            if self.floating_avatar_label is not None and self.avatar_window is not None:
                self._render_floating_avatar(frame)
        except Exception:
            pass

    def _avatar_video_loop(self):
        """Decode one small frame at a time and loop the clip for the current state."""
        while not self._avatar_stop.is_set():
            with self._avatar_mode_lock:
                mode = self._avatar_mode
            video_path = self._avatar_video_path(mode)
            if not video_path.is_file():
                print(f"[Jarvis Avatar] Character video not found: {video_path}")
                self._avatar_stop.wait(1.0)
                continue

            reader = None
            try:
                reader = imageio_ffmpeg.read_frames(
                    str(video_path),
                    pix_fmt="rgba",
                    bits_per_pixel=32,
                    output_params=[
                        "-vf",
                        "fps=12,colorkey=black:0.10:0.03,scale=360:640:flags=fast_bilinear,format=rgba",
                    ],
                )
                metadata = next(reader)
                width, height = metadata["size"]
                source_fps = max(float(metadata.get("fps", 24.0)), 1.0)
                frame_delay = 1.0 / min(source_fps, 12.0)
                for frame in reader:
                    if self._avatar_stop.is_set():
                        break
                    with self._avatar_mode_lock:
                        if mode != self._avatar_mode:
                            break
                    self._queue_avatar_frame(frame, (width, height), mode)
                    if self._avatar_stop.wait(frame_delay):
                        break
            except Exception as exc:
                print(f"[Jarvis Avatar] Video playback note: {exc}")
                self._avatar_stop.wait(1.0)
            finally:
                if reader is not None:
                    try:
                        reader.close()
                    except Exception:
                        pass

    def _create_command_bar(self):
        bar = ctk.CTkFrame(self, fg_color="transparent", corner_radius=16, border_width=0)
        self.command_bar = bar
        bar.pack(side="bottom", fill="x", padx=18, pady=(5, 10))

        # Push to Talk Action
        self.btn_ptt = ctk.CTkButton(
            bar,
            text="🎙 Speak to Jarvis",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#285E68",
            hover_color="#347783",
            text_color="#E6FBFF",
            border_width=0,
            width=135,
            height=42,
            corner_radius=12,
            command=self._manual_ptt_trigger
        )
        self.btn_ptt.pack(side="left", padx=(12, 6), pady=10)

        # Operating Mode: Chat (single conversational turn) vs Agent
        # (autonomous multi-step execution). The selector is always visible.
        self.mode_selector = ctk.CTkSegmentedButton(
            bar,
            values=["Chat", "Agent"],
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            selected_color="#285E68",
            selected_hover_color="#347783",
            unselected_color="#242832",
            unselected_hover_color="#2C313E",
            text_color="#E6FBFF",
            height=42,
            corner_radius=12
        )
        self.mode_selector.set("Chat")
        self.mode_selector.pack(side="left", padx=(6, 6), pady=10)

        # Input Prompt Field
        self.txt_command = ctk.CTkEntry(
            bar,
            placeholder_text="Enter instruction for JARVIS (e.g. 'open terminal', 'system status', 'search web')...",
            placeholder_text_color="#929AA8",
            font=ctk.CTkFont(family="Segoe UI", size=13),
            fg_color="#242832",
            text_color=COLOR_TEXT_PRIMARY,
            border_width=0,
            height=42,
            corner_radius=12
        )
        self.txt_command.pack(side="left", fill="x", expand=True, padx=6, pady=10)
        self.txt_command.bind("<Return>", lambda _: self._submit_command())

        # Submit Action
        self.btn_submit = ctk.CTkButton(
            bar,
            text="Execute ➢",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#4D82E8",
            hover_color="#6092F0",
            text_color=COLOR_TEXT_PRIMARY,
            width=105,
            height=42,
            corner_radius=12,
            command=self._submit_command
        )
        self.btn_submit.pack(side="right", padx=(6, 12), pady=10)

        # Stop control for running agent tasks; hidden while idle or in chat.
        self.btn_stop = ctk.CTkButton(
            bar,
            text="■ Stop",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#8A1E3C",
            hover_color=COLOR_CRIMSON,
            text_color=COLOR_TEXT_PRIMARY,
            width=95,
            height=42,
            corner_radius=12,
            command=self._on_stop_agent_task
        )

    # ============================================================
    # CHAT & DIALOGUE RENDERER
    # ============================================================

    def _append_entry(self, speaker, text, is_assistant=False):
        row = ctk.CTkFrame(self.chat_viewport, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=4)

        bubble_bg = "#202B35" if is_assistant else "#29364A"
        side_align = "left" if is_assistant else "right"

        bubble = ctk.CTkFrame(row, fg_color=bubble_bg, corner_radius=16, border_width=0)
        bubble.pack(side=side_align, padx=4)

        lbl_sender = ctk.CTkLabel(
            bubble,
            text=f"◈ {speaker}",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color="#A8EAF4" if is_assistant else "#AFC8F4"
        )
        lbl_sender.pack(anchor="w", padx=12, pady=(6, 2))

        lbl_body = ctk.CTkLabel(
            bubble,
            text=text,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            text_color=COLOR_TEXT_PRIMARY,
            justify="left",
            wraplength=640
        )
        lbl_body.pack(anchor="w", padx=12, pady=(0, 8))

        self.after(50, lambda: self.chat_viewport._parent_canvas.yview_moveto(1.0))

    # ============================================================
    # COMMAND DISPATCHING & SYNCHRONIZED VOICE
    # ============================================================

    def _submit_command(self):
        text = self.txt_command.get().strip()
        if not text or self._is_busy:
            return
        self.txt_command.delete(0, "end")
        self._dispatch_instruction(text)

    def _post_if_current(self, seq, update):
        """Deliver a worker update on the GUI thread only while its task is current.

        Sequence numbers come from task_sequence: a callback from a task that
        was stopped, or superseded by a newer one, is dropped instead of
        overwriting the current conversation state.
        """
        if not self.task_sequence.is_current(seq):
            return
        try:
            self.after(0, update)
        except Exception:
            pass

    def _dispatch_instruction(self, text, is_voice_command=False):
        if self._is_busy:
            return
        self._is_busy = True
        seq = self.task_sequence.next()
        self._agent_cancel = threading.Event()
        agent_mode = self.mode_selector.get() == "Agent"
        self.btn_submit.configure(state="disabled", text="Advising...")
        if agent_mode:
            self.btn_stop.pack(side="right", padx=(0, 6), pady=10, before=self.btn_submit)
        self._append_entry("Master", text, is_assistant=False)

        def _on_tool(tool_name, args):
            self._post_if_current(seq, lambda: self._on_status_change(f"EXECUTING: {tool_name}"))

        def _on_status(status):
            self._post_if_current(seq, lambda: self._on_status_change(status))

        def _worker():
            start_time = time.time()
            try:
                if agent_mode:
                    response = self.agent_controller.run(
                        text,
                        on_status=_on_status,
                        on_tool_callback=_on_tool,
                        cancel_event=self._agent_cancel,
                        max_iterations=int(self.config.get('agent_max_iterations', 20)),
                        is_voice_command=is_voice_command,
                    )
                    spoken_response = response
                else:
                    response = self.agent.process(
                        text,
                        on_tool_callback=_on_tool,
                        is_voice_command=is_voice_command
                    )
                    spoken_response = self.agent.last_spoken_response or response
            except Exception as exc:
                try:
                    print(f"[Jarvis UI] Command processing error: {exc}")
                except Exception:
                    pass
                response = f"I ran into an unexpected issue, Master: {exc}"
                spoken_response = "I ran into an unexpected issue, Master."
            duration = time.time() - start_time

            self._post_if_current(seq, lambda: self._render_resolution(seq, response, duration, spoken_response))

        threading.Thread(target=_worker, daemon=True).start()

    def _on_stop_agent_task(self):
        """Stop the running agent task cooperatively and unblock the UI now.

        The controller checks the cancel event before every LLM request and
        before every tool execution; one already-dispatched call still runs to
        completion. Its late result is dropped by the sequence guard.
        """
        if not self._is_busy:
            return
        if self._agent_cancel:
            self._agent_cancel.set()
        self._on_status_change("AGENT_STOPPING")
        self.task_sequence.next()  # invalidate the stopped task's callbacks
        self._append_entry("JARVIS", "Task stopped, Master.", is_assistant=True)
        self._release_ui()

    def _release_ui(self):
        self._is_busy = False
        self.btn_submit.configure(state="normal", text="Execute ➢")
        self.btn_stop.pack_forget()
        self._on_status_change("IDLE_LISTENING")

    def _render_resolution(self, seq, response, duration, spoken_response=None):
        if not self.task_sequence.is_current(seq):
            return  # stale result from a stopped or superseded task
        self._append_entry("JARVIS", f"{response}  ({duration:.1f}s)", is_assistant=True)
        self._release_ui()

        # Synchronous audio answer delivered with identical speed and poise
        self.speaker.speak_async(spoken_response or response)

    # ============================================================
    # MIC DIAGNOSTIC & CALIBRATION MODAL
    # ============================================================

    def _open_mic_diagnostic_modal(self):
        """Opens a dedicated interactive window to test & select microphones."""
        modal = ctk.CTkToplevel(self)
        modal.title("Microphone Hardware Diagnostic & Calibration")
        modal.geometry("540x480")
        modal.configure(fg_color=COLOR_PANEL)
        modal.grab_set()

        lbl_heading = ctk.CTkLabel(
            modal,
            text="◈ Microphone Calibration Suite",
            font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
            text_color=COLOR_CYAN
        )
        lbl_heading.pack(anchor="w", padx=20, pady=(18, 6))

        lbl_instruct = ctk.CTkLabel(
            modal,
            text="Verify your audio hardware responds properly. Speak into your mic and observe the live meter.",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_SECONDARY,
            wraplength=480,
            justify="left"
        )
        lbl_instruct.pack(anchor="w", padx=20, pady=(0, 14))

        # Device Selection Dropdown
        devices = MicrophoneManager.get_input_devices()
        dev_map = {f"#{d['index']} - {d['name']}": d['index'] for d in devices}
        dev_options = list(dev_map.keys()) if dev_map else ["No input devices detected"]

        current_selection = dev_options[0]
        for opt, idx in dev_map.items():
            if idx == self.mic_manager.device_index:
                current_selection = opt
                break

        lbl_select = ctk.CTkLabel(
            modal,
            text="Select Audio Device:",
            font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
            text_color=COLOR_TEXT_PRIMARY
        )
        lbl_select.pack(anchor="w", padx=20, pady=(4, 2))

        combo_dev = ctk.CTkComboBox(
            modal,
            values=dev_options,
            width=480,
            height=34,
            corner_radius=8,
            fg_color="#0A111E",
            border_color=COLOR_BORDER
        )
        combo_dev.set(current_selection)
        combo_dev.pack(padx=20, pady=(0, 12))

        # Live Diagnostic Gauge
        gauge_box = ctk.CTkFrame(modal, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
        gauge_box.pack(fill="x", padx=20, pady=10)

        lbl_gauge_title = ctk.CTkLabel(
            gauge_box,
            text="Live Audio Input Level Meter:",
            font=ctk.CTkFont(family="Segoe UI", size=12),
            text_color=COLOR_TEXT_PRIMARY
        )
        lbl_gauge_title.pack(anchor="w", padx=14, pady=(10, 4))

        gauge_bar = ctk.CTkProgressBar(
            gauge_box,
            width=440,
            height=14,
            corner_radius=7,
            fg_color="#0A111E",
            progress_color=COLOR_EMERALD
        )
        gauge_bar.pack(padx=14, pady=(0, 8))
        gauge_bar.set(0.0)

        lbl_metric = ctk.CTkLabel(
            gauge_box,
            text="RMS: 0.00  |  Peak: 0 / 32767  |  Status: Standby",
            font=ctk.CTkFont(family="Consolas", size=11),
            text_color=COLOR_CYAN
        )
        lbl_metric.pack(anchor="w", padx=14, pady=(0, 10))

        is_testing = [False]

        def _safe_update_ui(prog, status_str):
            try:
                if modal.winfo_exists() and gauge_bar.winfo_exists():
                    gauge_bar.set(prog)
                    lbl_metric.configure(text=status_str)
            except Exception:
                pass

        def _run_live_monitor():
            while is_testing[0]:
                try:
                    if not modal.winfo_exists():
                        break
                    selected_text = combo_dev.get()
                    chosen_idx = dev_map.get(selected_text, self.mic_manager.device_index)
                    self.mic_manager.device_index = chosen_idx

                    rms, peak, max_val = self.mic_manager.test_microphone_level(duration=0.20)
                    norm_progress = min(1.0, rms / 600.0)

                    status_label = "Loud & Clear" if rms > 150 else ("Faint sound detected" if rms > 30 else "Silent / Ambient")
                    metric_str = f"RMS: {rms:.2f}  |  Peak: {peak} / 32767  |  Status: {status_label}"
                    modal.after(0, lambda p=norm_progress, s=metric_str: _safe_update_ui(p, s))
                except Exception:
                    break
                time.sleep(0.04)

        def _toggle_test():
            if is_testing[0]:
                is_testing[0] = False
                btn_start.configure(text="▶ Start Live Ingestion Test", fg_color="#103652")
            else:
                is_testing[0] = True
                btn_start.configure(text="⏹ Stop Test", fg_color=COLOR_CRIMSON)
                t = threading.Thread(target=_run_live_monitor, daemon=True)
                t.start()

        btn_start = ctk.CTkButton(
            modal,
            text="▶ Start Live Ingestion Test",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#103652",
            hover_color="#174E76",
            text_color=COLOR_CYAN,
            height=36,
            corner_radius=8,
            command=_toggle_test
        )
        btn_start.pack(padx=20, pady=8)

        def _apply_device():
            is_testing[0] = False
            selected_text = combo_dev.get()
            chosen_idx = dev_map.get(selected_text, 2)
            self.mic_manager.device_index = chosen_idx
            self.config['mic_device_index'] = chosen_idx
            save_config(self.config)

            try:
                curr_dev = sd.query_devices(chosen_idx)
                self.lbl_active_device.configure(text=f"Mic Source: #{chosen_idx}: {curr_dev['name']}")
            except:
                pass

            self.speaker.speak_async("Microphone calibration saved, Master.")
            modal.after(100, modal.destroy)

        btn_apply = ctk.CTkButton(
            modal,
            text="✔ Confirm & Save Active Microphone",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color="#0066FF",
            hover_color="#0052CC",
            text_color=COLOR_TEXT_PRIMARY,
            height=36,
            corner_radius=8,
            command=_apply_device
        )
        btn_apply.pack(padx=20, pady=(4, 16))

        def _on_modal_close():
            is_testing[0] = False
            modal.after(100, modal.destroy)

        modal.protocol("WM_DELETE_WINDOW", _on_modal_close)

    # ============================================================
    # VOICE CALLBACKS
    # ============================================================

    def _manual_ptt_trigger(self):
        if self._is_busy:
            return
        self._on_status_change("LISTENING_COMMAND")
        self.speaker.speak_async("Listening, Master.")

        def _ptt_worker():
            audio = self.mic_manager.capture_utterance(
                max_seconds=8.0,
                silence_timeout=1.4,
                meter_callback=self._on_audio_meter
            )
            transcript = self.mic_manager.transcribe(audio)
            if transcript:
                self.after(0, lambda: self._dispatch_instruction(transcript, is_voice_command=True))
            else:
                self.speaker.speak_async("I failed to catch that, Master.")
                self.after(0, lambda: self._on_status_change("IDLE_LISTENING"))

        threading.Thread(target=_ptt_worker, daemon=True).start()

    def _on_wake_invoked(self):
        self.after(0, lambda: self._on_status_change("WAKE_TRIGGERED"))

    def _on_voice_command(self, text):
        self.after(0, lambda: self._dispatch_instruction(text, is_voice_command=True))

    def _draw_audio_visualizer(self):
        """Draw a quiet, rounded waveform outside the character portrait."""
        canvas = getattr(self, "audio_visualizer", None)
        if canvas is None or not canvas.winfo_exists():
            return
        canvas.delete("wave")
        width = max(canvas.winfo_width(), 260)
        height = max(canvas.winfo_height(), 28)
        count = 30
        center_y = height / 2
        spacing = width / (count + 1)
        level = getattr(self, "_visualizer_level", 0.0)
        phase = getattr(self, "_visualizer_phase", 0)
        palette = ("#53646F", "#5D7A84", "#668F99", "#72AEB8", "#82DFF0")
        for index in range(count):
            envelope = 0.25 + 0.75 * abs(math.sin((index * 0.62) + phase * 0.18))
            bar_height = 2.5 + level * (height * 0.72) * envelope
            x = spacing * (index + 1)
            color_index = min(len(palette) - 1, int(envelope * (len(palette) - 1)))
            canvas.create_line(
                x, center_y - bar_height / 2, x, center_y + bar_height / 2,
                fill=palette[color_index], width=3, capstyle=tk.ROUND, tags="wave"
            )
        self._visualizer_phase = (phase + 1) % 1000

    def _on_audio_meter(self, rms):
        """Route microphone energy to an interface-colored waveform."""
        try:
            normalized = min(1.0, float(rms) / 900.0)
            now = time.monotonic()
            with self._visualizer_update_lock:
                if now - self._last_visualizer_update < 0.06:
                    return
                self._last_visualizer_update = now
            self.after(0, lambda n=normalized: self._update_audio_visualizer(n))
        except Exception:
            pass

    def _update_audio_visualizer(self, level):
        self._visualizer_level = level
        self._draw_audio_visualizer()

    def _on_status_change(self, status):
        status_map = {
            "IDLE_LISTENING": ("LISTENING", "#9ABFB9"),
            "PROCESSING_AUDIO": ("PROCESSING", "#D7BD83"),
            "WAKE_TRIGGERED": ("READY", COLOR_CYAN),
            "LISTENING_COMMAND": ("YOUR TURN", "#D7BD83"),
            "MIC_MUTED": ("MIC MUTED", "#D7BD83"),
            "SPEAKING": ("SPEAKING", COLOR_EMERALD),
            "AGENT_THINKING": ("THINKING", COLOR_CYAN),
            "AGENT_WAITING_MODEL": ("WAITING FOR MODEL", "#D7BD83"),
            "AGENT_STOPPING": ("STOPPING", COLOR_AMBER),
            "AGENT_STOPPED": ("TASK STOPPED", COLOR_CRIMSON),
            "AGENT_COMPLETE": ("TASK COMPLETE", COLOR_EMERALD),
            "AGENT_FAILED": ("TASK FAILED", COLOR_CRIMSON),
            "AGENT_ITERATION_LIMIT": ("ITERATION LIMIT", COLOR_AMBER),
            "AGENT_LOOP_DETECTED": ("LOOP STOPPED", COLOR_AMBER),
        }

        badge_text, col = status_map.get(status, (str(status).replace("_", " "), COLOR_CYAN))
        try:
            if self.winfo_exists() and hasattr(self, 'status_badge') and self.status_badge.winfo_exists():
                self.status_badge.configure(text=f"● {badge_text}", text_color=col, fg_color="transparent")
            if status == "MIC_MUTED":
                self._visualizer_level = 0.0
                self._draw_audio_visualizer()
        except Exception:
            pass


    def on_app_exit(self):
        self._avatar_stop.set()
        if self._agent_cancel:
            self._agent_cancel.set()
        try:
            self.voice_daemon.stop()
        except Exception:
            pass
        try:
            self.agent.close()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


def run_executive_deck():
    ctk.set_appearance_mode("Dark")
    ctk.set_default_color_theme("blue")
    deck = JarvisExecutiveDeck()
    deck.protocol("WM_DELETE_WINDOW", deck.on_app_exit)
    deck.deiconify()
    deck.update_idletasks()
    deck.mainloop()


launch_app = run_executive_deck


if __name__ == "__main__":
    run_executive_deck()
