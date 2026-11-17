"""UI dispatch regression tests (M1.1.1).

Covers the Enter-key -> dispatch -> render flow with stubbed voice hardware:

- Chat transcript is packed and visible after window construction.
- The user's message bubble appears immediately on submission, never
  duplicated, before any model response arrives.
- The Stop button lifecycle in Agent mode (shown while running, cancel
  reaches the controller, hidden afterwards; never shown in Chat mode).
- Status feedback while the model is processing ("THINKING" /
  "WAITING FOR MODEL"), including the agent's own on_status emission
  before each blocking LLM request.

Heavy externals (speaker, microphone, voice daemon, modal dialogs) are
replaced with stubs. The agent and agent controller stay real; only
their entry methods are gated or stubbed per test.

All deck tests share ONE deck instance: constructing and destroying many
Tk roots in a single process is not something the production app ever
does and occasionally wedges the Tcl event loop. One root per process
matches production; setUp resets the dispatch state between tests.
"""

import threading
import unittest
from types import SimpleNamespace

from jarvis.agent import JarvisAgent
from jarvis.llm.base import LLMResponse, ToolCall
from jarvis.agent_controller import TaskSequence
from jarvis.ui import main_window as mw

try:
    import customtkinter  # noqa: F401
    TK_AVAILABLE = True
except Exception:
    TK_AVAILABLE = False


# ---------------------------------------------------------------------------
# Stubbed voice hardware
# ---------------------------------------------------------------------------

class FakeSpeaker:
    def __init__(self, *args, **kwargs):
        self.spoken = []

    def speak_async(self, text, *args, **kwargs):
        self.spoken.append(text)

    def speak(self, text, *args, **kwargs):
        self.spoken.append(text)

    @staticmethod
    def get_output_devices():
        return []

    def set_output_device(self, name):
        pass

    @property
    def output_device_index(self):
        return None

    @property
    def is_speaking(self):
        return False


class FakeMicrophoneManager:
    def __init__(self, *args, **kwargs):
        self.device_index = 0

    @staticmethod
    def get_input_devices():
        return []

    def ensure_valid_device(self):
        pass

    def test_microphone_level(self, duration=0.2):
        return 0.0, 0, 0

    def capture_utterance(self, **kwargs):
        return b""

    def transcribe(self, audio_data):
        return ""


class FakeVoiceDaemon:
    def __init__(self, *args, **kwargs):
        self.is_muted = False
        self._is_active = False

    def set_muted(self, muted):
        self.is_muted = muted

    def start(self):
        self._is_active = True

    def stop(self):
        self._is_active = False

    def set_status(self, text):
        pass


# ---------------------------------------------------------------------------
# Gated fakes for the model-facing entry points
# ---------------------------------------------------------------------------

class GatedChatAgent:
    """Blocking stand-in for JarvisAgent.process."""

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = []
        self.kwargs = []

    def process(self, user_input, on_tool_callback=None, is_voice_command=False, **kwargs):
        self.calls.append(user_input)
        self.kwargs.append(kwargs)
        self.entered.set()
        self.release.wait(timeout=5)
        return "fake chat reply"


class GatedControllerRun:
    """Blocking stand-in for AgentController.run."""

    def __init__(self):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.cancel_event = None

    def run(self, task, on_status=None, on_tool_callback=None,
            cancel_event=None, max_iterations=20, is_voice_command=False):
        self.cancel_event = cancel_event
        self.entered.set()
        self.release.wait(timeout=5)
        return "late agent reply"


# ---------------------------------------------------------------------------
# Shared deck fixture: one Tk root for the whole module
# ---------------------------------------------------------------------------

_DECK = None


def get_deck():
    """Create the shared deck once, with stubbed hardware and no-op dialogs."""
    global _DECK
    if _DECK is None:
        originals = [
            (mw, "ButlerSpeaker", mw.ButlerSpeaker),
            (mw, "MicrophoneManager", mw.MicrophoneManager),
            (mw, "JarvisVoiceDaemon", mw.JarvisVoiceDaemon),
            (mw, "open_settings_modal", mw.open_settings_modal),
            (mw, "open_app_scan_modal", mw.open_app_scan_modal),
            (mw, "open_mic_diagnostic_modal", mw.open_mic_diagnostic_modal),
        ]
        mw.ButlerSpeaker = FakeSpeaker
        mw.MicrophoneManager = FakeMicrophoneManager
        mw.JarvisVoiceDaemon = FakeVoiceDaemon
        mw.open_settings_modal = lambda *a, **k: None
        mw.open_app_scan_modal = lambda *a, **k: None
        mw.open_mic_diagnostic_modal = lambda *a, **k: None
        try:
            _DECK = mw.JarvisExecutiveDeck()
        finally:
            for mod, name, value in originals:
                setattr(mod, name, value)
        _DECK.agent.configured = True
    return _DECK


def tearDownDeck():
    global _DECK
    if _DECK is not None:
        try:
            _DECK.avatar.stop()
        except Exception:
            pass
        try:
            _DECK.voice_daemon.stop()
        except Exception:
            pass
        try:
            _DECK.destroy()
        except Exception:
            pass
        _DECK = None


def bubble_texts(deck):
    """Return [(sender_label, body_label), ...] for every chat bubble."""
    entries = []
    for row in deck.chat_viewport.winfo_children():
        sender = body = None
        for bubble in row.winfo_children():
            for label in bubble.winfo_children():
                text = str(label.cget("text"))
                if text.startswith("\u25c8"):  # hollow diamond sender tag
                    sender = text
                else:
                    body = text
        if sender is not None or body is not None:
            entries.append((sender, body))
    return entries


def pump(deck, ms=250):
    """Run a real Tk event loop for `ms` milliseconds.

    A genuine mainloop is required so that worker-thread ``after()`` calls
    marshal onto the main thread exactly as they do in production. A second
    quit timer acts as a safety net in case the first fires early.
    """
    timers = [deck.after(ms, deck.quit), deck.after(ms * 4, deck.quit)]
    deck.mainloop()
    for timer in timers:
        try:
            deck.after_cancel(timer)
        except Exception:
            pass


@unittest.skipUnless(TK_AVAILABLE, "CustomTkinter/Tk is not available")
class DeckTestCase(unittest.TestCase):
    """Base: shared deck, clean dispatch state per test."""

    def setUp(self):
        self.deck = get_deck()
        self._gates = []

        # Snapshot everything a test might replace.
        self._orig_agent_process = self.deck.agent.process
        self._orig_controller_run = self.deck.agent_controller.run
        self._orig_status_change = self.deck._on_status_change
        self._orig_task_sequence = self.deck.task_sequence

    def tearDown(self):
        for gate in self._gates:
            gate.release.set()
        deck = self.deck
        deck._is_busy = False
        deck.agent.process = self._orig_agent_process
        deck.agent_controller.run = self._orig_controller_run
        deck._on_status_change = self._orig_status_change
        deck.task_sequence = TaskSequence()
        deck._agent_cancel = None
        deck.mode_selector.set("Chat")
        deck.btn_submit.configure(state="normal", text="Execute \u27a2")
        deck.btn_stop.pack_forget()
        for row in deck.chat_viewport.winfo_children():
            row.destroy()

    def track_gate(self, gate):
        self._gates.append(gate)
        return gate

    def submit(self, text):
        self.deck.txt_command.insert(0, text)
        self.deck._submit_command()


class ChatViewVisibilityTest(DeckTestCase):
    def test_chat_view_is_packed_and_visible_after_construction(self):
        parent_frame = self.deck.chat_viewport._parent_frame
        self.assertEqual(parent_frame.winfo_manager(), "pack")
        pump(self.deck, 120)
        self.assertTrue(parent_frame.winfo_ismapped())
        self.assertGreater(parent_frame.winfo_height(), 1)


class UserMessageRenderingTest(DeckTestCase):
    def test_user_message_appears_immediately_and_once(self):
        gate = self.track_gate(GatedChatAgent())
        self.deck.agent.process = gate.process

        self.submit("hello world")

        masters = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 Master"]
        self.assertEqual(len(masters), 1)
        self.assertEqual(masters[0][1], "hello world")

        # Busy guard: a second submission must not duplicate the bubble.
        self.deck._submit_command()
        masters = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 Master"]
        self.assertEqual(len(masters), 1)

        self.assertTrue(gate.entered.wait(2))
        gate.release.set()
        pump(self.deck)

        replies = [b for s, b in bubble_texts(self.deck)
                   if s == "\u25c8 JARVIS" and "fake chat reply" in b]
        self.assertEqual(len(replies), 1)

    def test_failed_request_produces_visible_error_feedback(self):
        def boom(user_input, on_tool_callback=None, is_voice_command=False, **kwargs):
            raise RuntimeError("boom")

        self.deck.agent.process = boom
        self.submit("break it")
        pump(self.deck)

        errors = [b for _, b in bubble_texts(self.deck)
                  if "I ran into an unexpected issue, Master: boom" in b]
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.deck.btn_submit.cget("text"), "Execute \u27a2")
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf LISTENING")


class StopButtonLifecycleTest(DeckTestCase):
    def test_stop_visible_during_agent_task_and_cancels_controller(self):
        gate = self.track_gate(GatedControllerRun())
        self.deck.agent_controller.run = gate.run
        self.deck.mode_selector.set("Agent")

        self.submit("do an agent task")
        self.assertTrue(gate.entered.wait(2))
        pump(self.deck, 120)

        self.assertEqual(self.deck.btn_stop.winfo_manager(), "pack")
        self.assertTrue(self.deck.btn_stop.winfo_ismapped())

        self.deck.btn_stop.invoke()

        self.assertIsNotNone(gate.cancel_event)
        self.assertTrue(gate.cancel_event.is_set())
        self.assertEqual(self.deck.btn_stop.winfo_manager(), "")
        self.assertTrue(any("Task stopped, Master." in b for _, b in bubble_texts(self.deck)))

        gate.release.set()
        pump(self.deck)
        # The late result belongs to an invalidated task and must be dropped.
        self.assertFalse(any("late agent reply" in b for _, b in bubble_texts(self.deck)))

    def test_stop_never_shown_for_chat_requests(self):
        gate = self.track_gate(GatedChatAgent())
        self.deck.agent.process = gate.process

        self.submit("just chatting")
        self.assertEqual(self.deck.btn_stop.winfo_manager(), "")

        gate.release.set()
        pump(self.deck)


class ModelActivityStatusTest(DeckTestCase):
    def test_badge_shows_thinking_in_chat_mode(self):
        gate = self.track_gate(GatedChatAgent())
        self.deck.agent.process = gate.process

        self.submit("hello")
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf THINKING")
        self.assertIn("on_status", gate.kwargs[0])

        gate.release.set()
        pump(self.deck)
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf LISTENING")

    def test_status_sequence_reports_waiting_and_executing_tools(self):
        seen = []
        original_change = self.deck._on_status_change
        self.deck._on_status_change = lambda status: (seen.append(status), original_change(status))

        def fake_process(user_input, on_tool_callback=None, is_voice_command=False, on_status=None):
            self.assertIsNotNone(on_status)
            on_status("AGENT_WAITING_MODEL")
            if on_tool_callback:
                on_tool_callback("system_info", {})
            on_status("AGENT_WAITING_MODEL")
            return "done reply"

        self.deck.agent.process = fake_process
        self.submit("check the system")
        pump(self.deck)

        self.assertEqual(
            seen,
            # AGENT_THINKING comes from the dispatcher (main thread, before the
            # request); the controller-style statuses flow through on_status.
            ["AGENT_THINKING", "AGENT_WAITING_MODEL", "EXECUTING: system_info",
             "AGENT_WAITING_MODEL", "IDLE_LISTENING"],
        )
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf LISTENING")


class AgentWaitingForModelStatusTest(unittest.TestCase):
    """agent.process must emit AGENT_WAITING_MODEL before each LLM request."""

    def setUp(self):
        self.agent = JarvisAgent(
            api_key="test-key",
            base_url="http://localhost:9",
            model="test-model",
            provider="openai",
        )
        # Keep the test hermetic: never persist messages or run real tools.
        self.agent._save_message = lambda *args, **kwargs: None
        self._original_execute_tool = None

    def tearDown(self):
        if self._original_execute_tool is not None:
            self._restore_execute_tool()

    def _stub_execute_tool(self, replacement):
        import jarvis.agent as agent_module
        self._original_execute_tool = agent_module.execute_tool
        agent_module.execute_tool = replacement

    def _restore_execute_tool(self):
        import jarvis.agent as agent_module
        agent_module.execute_tool = self._original_execute_tool
        self._original_execute_tool = None

    @staticmethod
    def _response(tool_calls, content):
        """Canonical LLMResponse with the scripted text / tool calls."""
        calls = [
            ToolCall(id=tc.id, name=tc.function.name, arguments=tc.function.arguments)
            for tc in (tool_calls or [])
        ]
        finish = 'tool_calls' if calls else 'stop'
        return LLMResponse(
            text=content or '',
            tool_calls=calls,
            finish_reason=finish,
            raw_finish_reason=finish,
            status='ok',
            usage=None,
            provider='openai',
            model='test-model',
        )

    def test_emits_waiting_for_model_before_first_request(self):
        events = []

        def fake_completion(messages):
            events.append("REQUEST")
            return self._response(None, "ok master")

        self.agent._create_chat_completion = fake_completion
        reply = self.agent.process("hi", on_status=events.append)

        self.assertEqual(reply, "ok master")
        self.assertEqual(events, ["AGENT_WAITING_MODEL", "REQUEST"])

    def test_emits_waiting_for_model_before_each_request_in_tool_loop(self):
        events = []
        calls = {"n": 0}

        def fake_completion(messages):
            calls["n"] += 1
            events.append("REQUEST")
            if calls["n"] == 1:
                tool_call = SimpleNamespace(
                    id="1",
                    function=SimpleNamespace(name="system_info", arguments="{}"),
                )
                return self._response([tool_call], None)
            return self._response(None, "all done")

        self.agent._create_chat_completion = fake_completion
        self._stub_execute_tool(lambda name, args: "tool-result")

        tool_calls_seen = []
        reply = self.agent.process(
            "hi",
            on_tool_callback=lambda name, args: tool_calls_seen.append(name),
            on_status=events.append,
        )

        self.assertEqual(reply, "all done")
        self.assertEqual(tool_calls_seen, ["system_info"])
        self.assertEqual(
            events,
            ["AGENT_WAITING_MODEL", "REQUEST", "AGENT_WAITING_MODEL", "REQUEST"],
        )


if __name__ == "__main__":
    unittest.main()
