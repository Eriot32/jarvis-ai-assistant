"""UI dispatch regression tests (M1.1.1 + M2 responsive chat).

Covers the Enter-key -> dispatch -> render flow with stubbed voice hardware:

- Chat transcript is packed and visible after window construction.
- The user's message bubble appears immediately on submission, never
  duplicated, before any model response arrives.
- The Send/Stop button lifecycle: one button that morphs to ■ Stop while
  a request runs; invoking it cancels the controller and restores Send.
- The assistant placeholder bubble: shows the activity text while the
  request runs, receives streamed fragments, and is replaced by the final
  reply (or removed on stop) so no stale placeholder survives.
- Enter submits, Shift+Enter inserts a newline.
- Status feedback while the model is processing ("THINKING" / "WAITING
  FOR MODEL"), including the controller's own on_status emission before
  each blocking LLM request.

Heavy externals (speaker, microphone, voice daemon, modal dialogs) are
replaced with stubs. The agent and agent controller stay real; only
their entry methods are gated or stubbed per test.

All deck tests share ONE deck instance: constructing and destroying many
Tk roots in a single process is not something the production app ever
does and occasionally wedges the Tcl event loop. One root per process
matches production; setUp resets the dispatch state between tests.
"""

import threading
import tkinter as tk
import unittest
from types import SimpleNamespace

from jarvis.agent import JarvisAgent
from jarvis.llm.base import LLMResponse, ToolCall
from jarvis.agent_controller import AgentController, TaskSequence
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

    def stop(self):
        pass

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
# Gated fakes for the model-facing entry point
# ---------------------------------------------------------------------------

class GatedControllerRun:
    """Blocking stand-in for AgentController.run."""

    def __init__(self, reply="late agent reply"):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.cancel_event = None
        self.kwargs = []
        self.reply = reply

    def run(self, task, on_status=None, on_tool_callback=None, on_delta=None,
            cancel_event=None, max_iterations=20, is_voice_command=False):
        self.cancel_event = cancel_event
        self.kwargs.append({'on_status': on_status, 'on_delta': on_delta})
        self.entered.set()
        self.release.wait(timeout=5)
        return self.reply


class StreamingControllerRun:
    """Blocking stand-in that streams fragments before releasing."""

    def __init__(self, fragments, reply="streamed reply"):
        self.entered = threading.Event()
        self.release = threading.Event()
        self.cancel_event = None
        self.fragments = fragments
        self.reply = reply
        self.received_deltas = []

    def run(self, task, on_status=None, on_tool_callback=None, on_delta=None,
            cancel_event=None, max_iterations=20, is_voice_command=False):
        self.cancel_event = cancel_event
        self.received_deltas.append(on_delta)
        self.entered.set()
        if on_delta is not None:
            for fragment in self.fragments:
                on_delta(fragment)
        self.release.wait(timeout=5)
        return self.reply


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
    """Return [(sender_label, body_text), ...] for every chat bubble."""
    entries = []
    for row in deck.chat_viewport.winfo_children():
        sender = body = None
        for bubble in row.winfo_children():
            for label in bubble.winfo_children():
                if isinstance(label, tk.Text):
                    body = label.get("1.0", "end-1c")
                    continue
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
        self._orig_controller_run = self.deck.agent_controller.run
        self._orig_status_change = self.deck._on_status_change
        self._orig_task_sequence = self.deck.task_sequence

    def tearDown(self):
        for gate in self._gates:
            gate.release.set()
        deck = self.deck
        deck._is_busy = False
        deck.agent_controller.run = self._orig_controller_run
        deck._on_status_change = self._orig_status_change
        deck.task_sequence = TaskSequence()
        deck._agent_cancel = None
        deck._active_placeholder = None
        deck.command_bar.set_running(False)
        for row in deck.chat_viewport.winfo_children():
            row.destroy()

    def track_gate(self, gate):
        self._gates.append(gate)
        return gate

    def submit(self, text):
        self.deck.command_bar.set_text(text)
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
        gate = self.track_gate(GatedControllerRun(reply="fake chat reply"))
        self.deck.agent_controller.run = gate.run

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
        def boom(task, **kwargs):
            raise RuntimeError("boom")

        self.deck.agent_controller.run = boom
        self.submit("break it")
        pump(self.deck)

        errors = [b for _, b in bubble_texts(self.deck)
                  if "I ran into an unexpected issue, Master: boom" in b]
        self.assertEqual(len(errors), 1)
        self.assertEqual(self.deck.command_bar.btn_submit.cget("text"), "Send")
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf LISTENING")


class StopButtonLifecycleTest(DeckTestCase):
    def test_button_morphs_to_stop_and_cancels_controller(self):
        gate = self.track_gate(GatedControllerRun())
        self.deck.agent_controller.run = gate.run

        self.submit("tell me about the weather")
        self.assertTrue(gate.entered.wait(2))
        pump(self.deck, 120)

        # The single action button is now the Stop control.
        self.assertEqual(self.deck.command_bar.btn_submit.cget("text"), "\u25a0 Stop")
        self.assertTrue(self.deck.command_bar.btn_submit.winfo_ismapped())

        self.deck.command_bar.btn_submit.invoke()

        self.assertIsNotNone(gate.cancel_event)
        self.assertTrue(gate.cancel_event.is_set())
        self.assertEqual(self.deck.command_bar.btn_submit.cget("text"), "Send")
        self.assertTrue(any("Task stopped, Master." in b for _, b in bubble_texts(self.deck)))
        # The placeholder is gone: the stopped note is the only JARVIS bubble.
        jars = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 JARVIS"]
        self.assertEqual(len(jars), 1)

        gate.release.set()
        pump(self.deck)
        # The late result belongs to an invalidated task and must be dropped.
        self.assertFalse(any("late agent reply" in b for _, b in bubble_texts(self.deck)))


class PlaceholderLifecycleTest(DeckTestCase):
    def test_placeholder_shows_activity_then_final_reply_replaces_it(self):
        gate = self.track_gate(GatedControllerRun(reply="the final answer"))
        self.deck.agent_controller.run = gate.run

        self.submit("long question")
        jars = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 JARVIS"]
        self.assertEqual(len(jars), 1)
        self.assertEqual(jars[0][1], "Thinking\u2026")

        gate.release.set()
        pump(self.deck)

        # Exactly one JARVIS bubble remains: the placeholder was replaced,
        # not duplicated.
        jars = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 JARVIS"]
        self.assertEqual(len(jars), 1)
        self.assertIn("the final answer", jars[0][1])

    def test_activity_text_tracks_tool_execution(self):
        activities = []
        original_activity = self.deck.chat_viewport.set_activity

        def record_activity(handle, text):
            activities.append(text)
            original_activity(handle, text)

        self.deck.chat_viewport.set_activity = record_activity

        def fake_run(task, on_status=None, on_tool_callback=None, **kwargs):
            on_status("AGENT_WAITING_MODEL")
            if on_tool_callback:
                on_tool_callback("system_info", {})
            on_status("AGENT_PROCESSING_RESULTS")
            return "report"

        self.deck.agent_controller.run = fake_run
        self.submit("check the system")
        pump(self.deck)
        self.deck.chat_viewport.set_activity = original_activity

        bodies = [b for s, b in bubble_texts(self.deck) if s == "\u25c8 JARVIS"]
        self.assertEqual(len(bodies), 1)
        self.assertIn("Running system_info\u2026", activities)
        self.assertIn("Processing results\u2026", activities)
        self.assertIn("report", bodies[0])


class StreamingDeltaTest(DeckTestCase):
    def test_streamed_fragments_render_into_placeholder_then_final(self):
        gate = self.track_gate(StreamingControllerRun(["Hello", " world"]))
        self.deck.agent_controller.run = gate.run

        self.submit("stream something")
        self.assertTrue(gate.entered.wait(2))
        pump(self.deck, 120)

        # Fragments posted from the worker thread render into the live
        # placeholder while the request is still running.
        jars = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 JARVIS"]
        self.assertEqual(len(jars), 1)
        self.assertIn("Hello world", jars[0][1])
        self.assertEqual(self.deck.command_bar.btn_submit.cget("text"), "\u25a0 Stop")

        gate.release.set()
        pump(self.deck)

        finals = [b for s, b in bubble_texts(self.deck)
                  if s == "\u25c8 JARVIS" and "streamed reply" in b]
        self.assertEqual(len(finals), 1)
        jars = [(s, b) for s, b in bubble_texts(self.deck) if s == "\u25c8 JARVIS"]
        self.assertEqual(len(jars), 1)

    def test_on_delta_callback_reaches_controller_run(self):
        gate = self.track_gate(GatedControllerRun())
        self.deck.agent_controller.run = gate.run
        self.submit("hi")
        self.assertTrue(gate.entered.wait(2))
        self.assertIsNotNone(gate.kwargs[0]["on_delta"])
        gate.release.set()
        pump(self.deck)

    def test_rapid_consecutive_submits_are_guarded(self):
        gate = self.track_gate(GatedControllerRun(reply="only one reply"))
        self.deck.agent_controller.run = gate.run

        self.submit("first")
        # The command bar is running: a second submit must be a no-op.
        self.deck.command_bar.set_text("second")
        self.deck._submit_command()
        self.assertTrue(gate.entered.wait(2))

        masters = [b for s, b in bubble_texts(self.deck) if s == "\u25c8 Master"]
        self.assertEqual(len(masters), 1)
        self.assertIn("first", masters[0])

        gate.release.set()
        pump(self.deck)
        finals = [b for s, b in bubble_texts(self.deck)
                  if s == "\u25c8 JARVIS" and "only one reply" in b]
        self.assertEqual(len(finals), 1)


class EnterVsShiftEnterTest(DeckTestCase):
    def test_enter_submits_and_shift_enter_inserts_newline(self):
        gate = self.track_gate(GatedControllerRun())
        self.deck.agent_controller.run = gate.run
        bar = self.deck.command_bar

        bar.set_text("line one")
        self.assertEqual(bar._handle_shift_return(None), "break")
        self.assertEqual(bar.txt_command.get("1.0", "end-1c"), "line one\n")
        # Submission text strips the trailing newline.
        self.assertEqual(bar.get_input(), "line one")
        self.assertFalse(gate.entered.is_set())

        self.assertEqual(bar._handle_return(None), "break")
        self.assertTrue(gate.entered.wait(2))
        gate.release.set()
        pump(self.deck)

    def test_enter_does_not_submit_while_running(self):
        gate = self.track_gate(GatedControllerRun())
        self.deck.agent_controller.run = gate.run

        self.submit("running task")
        self.assertTrue(gate.entered.wait(2))

        bar = self.deck.command_bar
        bar.set_text("queued text")
        self.assertEqual(bar._handle_return(None), "break")
        masters = [b for s, b in bubble_texts(self.deck) if s == "\u25c8 Master"]
        self.assertEqual(len(masters), 1)

        gate.release.set()
        pump(self.deck)


class ModelActivityStatusTest(DeckTestCase):
    def test_badge_shows_thinking_while_request_runs(self):
        gate = self.track_gate(GatedControllerRun())
        self.deck.agent_controller.run = gate.run

        self.submit("hello")
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf THINKING")
        self.assertIsNotNone(gate.kwargs[0]["on_status"])

        gate.release.set()
        pump(self.deck)
        self.assertEqual(self.deck.avatar.status_badge.cget("text"), "\u25cf LISTENING")

    def test_status_sequence_reports_waiting_and_executing_tools(self):
        seen = []
        original_change = self.deck._on_status_change
        self.deck._on_status_change = lambda status: (seen.append(status), original_change(status))

        def fake_run(task, on_status=None, on_tool_callback=None, **kwargs):
            self.assertIsNotNone(on_status)
            on_status("AGENT_WAITING_MODEL")
            if on_tool_callback:
                on_tool_callback("system_info", {})
            on_status("AGENT_WAITING_MODEL")
            return "done reply"

        self.deck.agent_controller.run = fake_run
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
    """The unified flow must emit AGENT_WAITING_MODEL before each LLM request."""

    def setUp(self):
        self.agent = JarvisAgent(
            api_key="test-key",
            base_url="http://localhost:9",
            model="test-model",
            provider="openai",
        )
        # Keep the test hermetic: never persist messages or run real tools.
        self.agent._save_message = lambda *args, **kwargs: None
        self.controller = AgentController(self.agent)
        self._original_execute_tool = None

    def tearDown(self):
        if self._original_execute_tool is not None:
            self._restore_execute_tool()

    def _stub_execute_tool(self, replacement):
        import jarvis.agent_controller as controller_module
        self._original_execute_tool = controller_module.execute_tool
        controller_module.execute_tool = replacement

    def _restore_execute_tool(self):
        import jarvis.agent_controller as controller_module
        controller_module.execute_tool = self._original_execute_tool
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

        def fake_completion(messages, **kwargs):
            events.append("REQUEST")
            return self._response(None, "ok master")

        self.agent._create_chat_completion = fake_completion
        reply = self.controller.run("hi", on_status=events.append)

        self.assertEqual(reply, "ok master")
        self.assertEqual(
            events,
            ["AGENT_THINKING", "AGENT_WAITING_MODEL", "REQUEST", "AGENT_COMPLETE"],
        )

    def test_emits_waiting_for_model_before_each_request_in_tool_loop(self):
        events = []
        calls = {"n": 0}

        def fake_completion(messages, **kwargs):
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
        reply = self.controller.run(
            "hi",
            on_tool_callback=lambda name, args: tool_calls_seen.append(name),
            on_status=events.append,
        )

        self.assertEqual(reply, "all done")
        self.assertEqual(tool_calls_seen, ["system_info"])
        self.assertEqual(
            events,
            ["AGENT_THINKING", "AGENT_WAITING_MODEL", "REQUEST",
             "AGENT_PROCESSING_RESULTS", "AGENT_WAITING_MODEL", "REQUEST",
             "AGENT_COMPLETE"],
        )

    def test_forwards_streaming_kwargs_to_llm_gateway(self):
        received = {}

        def fake_completion(messages, on_delta=None, cancel_event=None,
                            tool_choice='auto'):
            received["on_delta"] = on_delta
            received["cancel_event"] = cancel_event
            received["tool_choice"] = tool_choice
            return self._response(None, "ok master")

        self.agent._create_chat_completion = fake_completion
        cancel = threading.Event()
        deltas = []
        sink = deltas.append
        reply = self.controller.run("hi", on_delta=sink, cancel_event=cancel)

        self.assertEqual(reply, "ok master")
        self.assertIs(received["on_delta"], sink)
        self.assertIs(received["cancel_event"], cancel)


if __name__ == "__main__":
    unittest.main()
