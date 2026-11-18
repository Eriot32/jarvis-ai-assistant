"""Main window: composition root for the J.A.R.V.I.S. executive deck.

JarvisExecutiveDeck wires the shared services (agent, voice, daemon) to the
console sections defined in ``jarvis.ui.components`` and the modal dialogs in
``jarvis.ui.dialogs``, and owns command dispatching and window lifecycle.
"""

import threading
import time

import customtkinter as ctk

from jarvis.config import load_config
from jarvis.agent import JarvisAgent
from jarvis.agent_controller import AgentController, TaskSequence
from jarvis.translation import detect_language
from jarvis.voice import ButlerSpeaker, MicrophoneManager, JarvisVoiceDaemon
from jarvis.ui.theme import COLOR_CANVAS
from jarvis.ui.components.avatar import AvatarController
from jarvis.ui.components.chat_view import ChatView
from jarvis.ui.components.command_bar import CommandBar
from jarvis.ui.components.header_bar import HeaderBar
from jarvis.ui.components.menu_bar import MenuBar
from jarvis.ui.dialogs.app_scan_modal import open_app_scan_modal
from jarvis.ui.dialogs.mic_diagnostic_modal import open_mic_diagnostic_modal
from jarvis.ui.dialogs.settings_modal import open_settings_modal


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

        # Core Components. No default provider/model exists: with nothing
        # configured the agent starts unconfigured and the boot settings
        # modal asks for explicit setup. A leftover plaintext api_key (main()
        # migration could not move it) is still honored until re-saved.
        self._credential_notice = ''
        if self.config.get('api_key'):
            self._credential_notice = (
                "Master, your API key is still stored in config.json. "
                "Open Settings, pick your provider, and save to move it "
                "into Windows Credential Manager.")
        self.agent = JarvisAgent(
            provider=self.config.get('provider'),
            api_key=self.config.get('api_key') or None,
            base_url=self.config.get('base_url'),
            model=self.config.get('model'),
            language=self.config.get('language', 'auto'),
            tool_router_fallback=self.config.get('tool_router_fallback', False),
        )
        self.speaker = ButlerSpeaker(
            rate=self.config.get('voice_rate', 1),
            volume=self.config.get('voice_volume', 100),
            on_speech_state=self._on_speech_state_change,
            output_device_index=self.config.get('speaker_device_index'),
            output_device_name=self.config.get('speaker_device_name'),
            on_voice_fallback=self._on_voice_fallback,
            tts_engine=self.config.get('tts_engine', 'edge'),
            tts_voice_id=self.config.get('tts_voice_id'),
            tts_voice_en=self.config.get('tts_voice_en'),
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
        # Dispatch plumbing: one controller, a monotonic task sequence for
        # stale-result rejection, and the cancel event of the current request.
        self.agent_controller = AgentController(self.agent)
        self.task_sequence = TaskSequence()
        self._agent_cancel = None
        self._active_placeholder = None

        # Build Console Sections
        self.header_bar = HeaderBar(self)
        self.menu_bar = MenuBar(self, self)
        # Compatibility aliases: the controls now live on their components,
        # but the deck (and smoke_ui) refer to them by their original names.
        self.btn_mic_diagnostic = self.menu_bar.btn_mic_diagnostic
        self.btn_settings = self.menu_bar.btn_settings
        self.avatar_placement_menu = self.menu_bar.avatar_placement_menu
        self.btn_mic_mute = self.menu_bar.btn_mic_mute
        self.speaker_output_menu = self.menu_bar.speaker_output_menu
        self.btn_test_voice = self.menu_bar.btn_test_voice

        self.command_bar = CommandBar(
            self,
            on_submit=self._submit_command,
            on_stop=self._on_stop_agent_task,
            on_ptt=self._manual_ptt_trigger,
        )
        self.btn_ptt = self.command_bar.btn_ptt
        self.txt_command = self.command_bar.txt_command
        self.btn_submit = self.command_bar.btn_submit

        self.workspace_panel = ctk.CTkFrame(self, fg_color="transparent")
        self.workspace_panel.pack(fill="both", expand=True, padx=26, pady=(2, 6))
        self.avatar = AvatarController(self, self.workspace_panel)
        self.avatar_panel = self.avatar.avatar_panel
        self.chat_viewport = ChatView(self.workspace_panel)

        # Initial Welcome
        self._append_entry("JARVIS", "Hi, Master. I’m here and ready whenever you are.", is_assistant=True)

        # Force Foreground Realization
        self._force_reveal()
        self.after(150, self._force_reveal)

        # Start Voice Daemon in Background
        self.avatar.start()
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
        if self._credential_notice:
            self.speaker.speak_async(self._credential_notice)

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
    # INTERFACE DELEGATES
    # ============================================================

    def _append_entry(self, speaker, text, is_assistant=False):
        self.chat_viewport.append_entry(speaker, text, is_assistant=is_assistant)

    def _on_status_change(self, status):
        self.avatar.set_status(status)
        self._show_activity(status)

    def _activity_text(self, status):
        if isinstance(status, str) and status.startswith("EXECUTING: "):
            return f"Running {status[len('EXECUTING: '):]}…"
        return {
            "AGENT_THINKING": "Thinking…",
            "AGENT_WAITING_MODEL": "Preparing response…",
            "AGENT_PROCESSING_RESULTS": "Processing results…",
            "AGENT_COMPLETE": "Finished",
            "AGENT_STOPPED": "Stopped",
            "AGENT_FAILED": "Error",
        }.get(status)

    def _show_activity(self, status):
        handle = self._active_placeholder
        if handle is None:
            return
        text = self._activity_text(status)
        if text:
            self.chat_viewport.set_activity(handle, text)

    def _show_streamed_text(self, text):
        handle = self._active_placeholder
        if handle is not None:
            self.chat_viewport.update_placeholder(handle, text)

    def _on_audio_meter(self, rms):
        self.avatar.on_audio_meter(rms)

    def _on_speech_state_change(self, is_speaking):
        self.avatar.on_speech_state_change(is_speaking)

    def _on_voice_fallback(self, notice):
        """No Indonesian voice installed: say so once, in the chat log."""
        try:
            self.after(0, lambda: self._append_entry("JARVIS", notice, is_assistant=True))
        except Exception:
            pass

    def _set_avatar_placement(self, placement):
        self.avatar.set_placement(placement)

    def _open_settings_modal(self, initial=False):
        open_settings_modal(self, initial=initial)

    def _open_app_scan_modal(self):
        open_app_scan_modal(self)

    def _open_mic_diagnostic_modal(self):
        open_mic_diagnostic_modal(self)

    # ============================================================
    # COMMAND DISPATCHING & SYNCHRONIZED VOICE
    # ============================================================

    def _submit_command(self):
        text = self.command_bar.get_input()
        if not text or self._is_busy:
            return
        self.command_bar.clear_input()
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
        # A new request replaces whatever Jarvis is still saying.
        self.speaker.stop()
        self._is_busy = True
        seq = self.task_sequence.next()
        self._agent_cancel = threading.Event()
        self.command_bar.set_running(True)
        self._append_entry("Master", text, is_assistant=False)
        self._active_placeholder = self.chat_viewport.add_placeholder()

        streamed_parts = []

        def _on_delta(fragment):
            if not self.task_sequence.is_current(seq):
                return
            streamed_parts.append(fragment)
            self._post_if_current(
                seq,
                lambda: self._show_streamed_text("".join(streamed_parts))
            )

        def _on_tool(tool_name, args):
            self._post_if_current(seq, lambda: self._on_status_change(f"EXECUTING: {tool_name}"))

        def _on_status(status):
            self._post_if_current(seq, lambda: self._on_status_change(status))

        def _worker():
            start_time = time.time()
            try:
                response = self.agent_controller.run(
                    text,
                    on_status=_on_status,
                    on_tool_callback=_on_tool,
                    on_delta=_on_delta,
                    cancel_event=self._agent_cancel,
                    max_iterations=int(self.config.get('agent_max_iterations', 20)),
                    is_voice_command=is_voice_command,
                )
                spoken_response = response
            except Exception as exc:
                try:
                    print(f"[Jarvis UI] Command processing error: {exc}")
                except Exception:
                    pass
                response = f"I ran into an unexpected issue, Master: {exc}"
                spoken_response = "I ran into an unexpected issue, Master."
            duration = time.time() - start_time

            self._post_if_current(seq, lambda: self._render_resolution(seq, response, duration, spoken_response))

        # Show activity before the blocking network request starts. This runs
        # on the Tk main thread; the controller re-emits the same status
        # from its own loop, which is harmless.
        self._on_status_change("AGENT_THINKING")
        threading.Thread(target=_worker, daemon=True).start()

    def _on_stop_agent_task(self):
        """Stop the running agent task cooperatively and unblock the UI now.

        The controller checks the cancel event before every LLM request and
        before every tool execution; one already-dispatched call still runs to
        completion. Its late result is dropped by the sequence guard.
        """
        if not self._is_busy:
            return
        self.speaker.stop()
        if self._agent_cancel:
            self._agent_cancel.set()
        self._on_status_change("AGENT_STOPPING")
        self.task_sequence.next()  # invalidate the stopped task's callbacks
        handle = self._active_placeholder
        if handle is not None:
            self.chat_viewport.remove_placeholder(handle)
        self._append_entry("JARVIS", "Task stopped, Master.", is_assistant=True)
        self._release_ui()

    def _release_ui(self):
        self._is_busy = False
        self._active_placeholder = None
        self.command_bar.set_running(False)
        self._on_status_change("IDLE_LISTENING")

    def _render_resolution(self, seq, response, duration, spoken_response=None):
        if not self.task_sequence.is_current(seq):
            return  # stale result from a stopped or superseded task
        handle = self._active_placeholder
        final_text = f"{response}  ({duration:.1f}s)"
        if handle is not None:
            self.chat_viewport.replace_placeholder(handle, final_text)
        else:
            self._append_entry("JARVIS", final_text, is_assistant=True)
        self._release_ui()

        # Speak in the language the text is actually written in, so canned
        # English reports keep the English voice while Indonesian replies get
        # the Indonesian one.
        spoken = spoken_response or response
        self.speaker.speak_async(
            spoken,
            language=detect_language(spoken) or self.agent.last_reply_language,
        )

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

    # ============================================================
    # LIFECYCLE
    # ============================================================

    def on_app_exit(self):
        try:
            self.speaker.stop()
        except Exception:
            pass
        self.avatar.stop()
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
