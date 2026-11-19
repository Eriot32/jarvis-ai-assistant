"""Avatar system: portrait panel, status badge, audio visualizer, and the
animated character (video decode loop, face compositing, floating window).

The controller owns the whole avatar column of the deck, including the
status badge and waveform that share its bottom row.
"""

import logging
import math
import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path

import customtkinter as ctk
import imageio_ffmpeg
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageTk

from jarvis.ui.theme import (
    COLOR_AMBER,
    COLOR_CANVAS,
    COLOR_CRIMSON,
    COLOR_CYAN,
    COLOR_EMERALD,
)


class _ExpectedVideoScaleNotice(logging.Filter):
    """Hide the repetitive size notice for our intentional half-size video decode."""
    def filter(self, record):
        return "The frame size for reading" not in record.getMessage()


logging.getLogger("imageio_ffmpeg").addFilter(_ExpectedVideoScaleNotice())


class AvatarController:
    """Owns the avatar panel, floating window, and animation pipelines."""

    def __init__(self, deck, workspace_panel):
        self.deck = deck
        self._avatar_stop = threading.Event()
        self._avatar_mode_lock = threading.Lock()
        self._avatar_mode = "idle"
        self._avatar_frames = queue.Queue(maxsize=1)
        self._last_visualizer_update = 0.0
        self._visualizer_update_lock = threading.Lock()
        self._center_avatar_image = None
        self._floating_avatar_image = None
        self._avatar_drag_origin = None
        self._latest_avatar_frame = None
        self.avatar_window = None

        self._create_avatar_panel(workspace_panel)

    # ============================================================
    # AVATAR PANEL (portrait + status badge + audio visualizer)
    # ============================================================
    def _create_avatar_panel(self, workspace_panel):
        """Show the user's portrait character above the conversation."""
        panel = ctk.CTkFrame(
            workspace_panel, fg_color="transparent", height=290,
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

    # ============================================================
    # PLACEMENT: CENTER PANEL <-> FLOATING WINDOW
    # ============================================================
    def set_placement(self, placement):
        if placement == "Floating window":
            self.avatar_panel.pack_forget()
            if self.avatar_window is None or not self.avatar_window.winfo_exists():
                self.avatar_window = tk.Toplevel(self.deck)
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
        before_widget = getattr(self.deck.chat_viewport, "_parent_frame", self.deck.chat_viewport)
        try:
            self.avatar_panel.pack(
                side="top", fill="x", expand=False, before=before_widget,
                padx=2, pady=(0, 4)
            )
        except Exception:
            self.deck.chat_viewport.pack_forget()
            self.avatar_panel.pack(side="top", fill="x", expand=False, padx=2, pady=(0, 4))
            self.deck.chat_viewport.pack(side="top", fill="both", expand=True, padx=2, pady=(0, 2))
        self.deck.after(20, self._render_center_avatar)
        self.deck.after(20, self._draw_audio_visualizer)
        placement_menu = getattr(self.deck, "avatar_placement_menu", None)
        if placement_menu is not None:
            placement_menu.set("Center panel")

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
        source_frame = source_frame or self._latest_avatar_frame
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

    # ============================================================
    # FACE COMPOSITING (center panel)
    # ============================================================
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
        source_frame = source_frame or self._latest_avatar_frame
        if source_frame is None or not self.avatar_frame_label.winfo_exists():
            return
        width = max(1, self.avatar_frame_label.winfo_width())
        height = max(1, self.avatar_frame_label.winfo_height())
        if width <= 1 or height <= 1:
            return
        is_talking = self._avatar_mode == "talking"
        phase = self._visualizer_phase
        frame = self._make_face_avatar(source_frame, is_talking=is_talking, phase=phase)
        frame.thumbnail((width, height), Image.Resampling.LANCZOS)
        self._center_avatar_image = ImageTk.PhotoImage(frame, master=self.avatar_frame_label)
        self.avatar_frame_label.configure(image=self._center_avatar_image, text="")

    # ============================================================
    # VIDEO DECODE + ANIMATION PIPELINE
    # ============================================================
    def _avatar_video_path(self, mode):
        filename = "while-talking-or-answering.mp4" if mode == "talking" else "while-silent.mp4"
        # parents[3]: this module lives at <repo>/jarvis/ui/components/avatar.py
        asset_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[3])) / "vtuber-assets"
        return asset_dir / filename

    def start(self):
        threading.Thread(target=self._avatar_video_loop, daemon=True).start()
        self.deck.after(50, self._poll_avatar_frame)
        self.deck.after(100, self._sync_avatar_to_speech)

    def stop(self):
        self._avatar_stop.set()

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
        self.deck.after(50, self._poll_avatar_frame)

    def _sync_avatar_to_speech(self):
        if self._avatar_stop.is_set():
            return
        speaking = bool(self.deck.speaker.is_speaking)
        mode = "talking" if speaking else "idle"
        self._set_avatar_mode(mode)
        if speaking:
            self.set_status("SPEAKING")
            pulse_level = 0.42 + 0.38 * abs(math.sin(self._visualizer_phase * 0.45))
            self._visualizer_level = pulse_level
            self._draw_audio_visualizer()
        self.deck.after(90, self._sync_avatar_to_speech)

    def on_speech_state_change(self, is_speaking):
        """Switch video clips immediately when the speech worker starts or finishes."""
        mode = "talking" if is_speaking else "idle"
        try:
            self.deck.after(0, self._set_avatar_mode, mode)
            self.deck.after(
                0,
                self.set_status,
                "SPEAKING" if is_speaking else ("MIC_MUTED" if self.deck.voice_daemon.is_muted else "IDLE_LISTENING"),
            )
            if not is_speaking:
                self.deck.after(0, self.update_visualizer, 0.0)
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
                        "fps=12,colorkey=0x0ACC17:0.25:0.08,colorkey=0x37B047:0.25:0.08,colorkey=white:0.08:0.04,colorkey=black:0.10:0.03,scale=360:640:flags=fast_bilinear,format=rgba",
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

    # ============================================================
    # AUDIO VISUALIZER + STATUS BADGE
    # ============================================================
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

    def on_audio_meter(self, rms):
        """Route microphone energy to an interface-colored waveform."""
        try:
            normalized = min(1.0, float(rms) / 900.0)
            now = time.monotonic()
            with self._visualizer_update_lock:
                if now - self._last_visualizer_update < 0.06:
                    return
                self._last_visualizer_update = now
            self.deck.after(0, lambda n=normalized: self.update_visualizer(n))
        except Exception:
            pass

    def update_visualizer(self, level):
        self._visualizer_level = level
        self._draw_audio_visualizer()

    def set_status(self, status):
        status_map = {
            "IDLE_LISTENING": ("LISTENING", "#9ABFB9"),
            "PROCESSING_AUDIO": ("PROCESSING", "#D7BD83"),
            "WAKE_TRIGGERED": ("READY", COLOR_CYAN),
            "LISTENING_COMMAND": ("YOUR TURN", "#D7BD83"),
            "MIC_MUTED": ("MIC MUTED", "#D7BD83"),
            "SPEAKING": ("SPEAKING", COLOR_EMERALD),
            "AGENT_THINKING": ("THINKING", COLOR_CYAN),
            "AGENT_WAITING_MODEL": ("WAITING FOR MODEL", "#D7BD83"),
            "AGENT_PROCESSING_RESULTS": ("PROCESSING RESULTS", COLOR_CYAN),
            "AGENT_STOPPING": ("STOPPING", COLOR_AMBER),
            "AGENT_STOPPED": ("TASK STOPPED", COLOR_CRIMSON),
            "AGENT_COMPLETE": ("TASK COMPLETE", COLOR_EMERALD),
            "AGENT_FAILED": ("TASK FAILED", COLOR_CRIMSON),
            "AGENT_ITERATION_LIMIT": ("ITERATION LIMIT", COLOR_AMBER),
            "AGENT_LOOP_DETECTED": ("LOOP STOPPED", COLOR_AMBER),
        }

        badge_text, col = status_map.get(status, (str(status).replace("_", " "), COLOR_CYAN))
        try:
            if self.deck.winfo_exists() and hasattr(self, 'status_badge') and self.status_badge.winfo_exists():
                self.status_badge.configure(text=f"● {badge_text}", text_color=col, fg_color="transparent")
            if status == "MIC_MUTED":
                self._visualizer_level = 0.0
                self._draw_audio_visualizer()
        except Exception:
            pass
