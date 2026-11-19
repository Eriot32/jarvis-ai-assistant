"""Dialogue archive: the scrollable chat transcript with message bubbles."""

import tkinter as tk

import customtkinter as ctk

from jarvis.ui.theme import (
    COLOR_BUBBLE_ASSISTANT,
    COLOR_BUBBLE_USER,
    COLOR_PRIMARY,
    COLOR_SENDER_ASSISTANT,
    COLOR_SENDER_USER,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)

_MAX_BODY_PX = 640  # matches the wrap width the old CTkLabel bubble used


class ChatView(ctk.CTkScrollableFrame):
    """Scrollable conversation transcript with speaker-styled bubbles."""

    def __init__(self, master, **kwargs):
        super().__init__(
            master,
            fg_color="transparent",
            corner_radius=14,
            height=180,
            **kwargs
        )
        # CTkScrollableFrame packs its internal _parent_frame; without this the
        # transcript (and every bubble in it) is built but never shown.
        self.pack(side="top", fill="both", expand=True, padx=2, pady=(0, 2))

        self._body_font = ctk.CTkFont(family="Segoe UI", size=13)
        self._char_width = self._body_font.measure("0") or 1

    def _build_bubble(self, speaker, text, body_color, is_assistant):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", padx=8, pady=4)

        bubble_bg = COLOR_BUBBLE_ASSISTANT if is_assistant else COLOR_BUBBLE_USER
        side_align = "left" if is_assistant else "right"

        bubble = ctk.CTkFrame(row, fg_color=bubble_bg, corner_radius=16, border_width=0)
        bubble.pack(side=side_align, padx=4)

        lbl_sender = ctk.CTkLabel(
            bubble,
            text=f"◈ {speaker}",
            font=ctk.CTkFont(family="Segoe UI", size=11, weight="bold"),
            text_color=COLOR_SENDER_ASSISTANT if is_assistant else COLOR_SENDER_USER
        )
        lbl_sender.pack(anchor="w", padx=12, pady=(6, 2))

        # Read-only Text (not a label) so the transcript text can be selected
        # and copied. Tk still lays it out while disabled; the height is fitted
        # from the real display lines once the widget is mapped.
        body = tk.Text(
            bubble,
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            wrap="word",
            bg=bubble_bg,
            fg=body_color,
            font=self._body_font,
            cursor="xterm",
            width=self._body_width(text),
            height=1,
            selectbackground=COLOR_PRIMARY,
            selectforeground=COLOR_TEXT_PRIMARY,
            state="disabled"
        )
        body.pack(anchor="w", padx=12, pady=(0, 8))
        self._set_body_text(body, text)
        body.bind("<Configure>", lambda _event, widget=body: self._fit_body(widget), add="+")
        self._schedule_fit(body)

        return row, body

    def _body_width(self, text):
        """Width in character cells that fits the widest line, capped."""
        widest = max(self._body_font.measure(line) for line in text.split("\n"))
        chars = (widest + self._char_width - 1) // self._char_width
        return max(1, min(_MAX_BODY_PX // self._char_width, chars))

    def _set_body_text(self, body, text, color=None):
        body.configure(state="normal")
        body.delete("1.0", "end")
        body.insert("1.0", text)
        body.configure(width=self._body_width(text))
        if color is not None:
            body.configure(fg=color)
        body.configure(state="disabled")

    def _schedule_fit(self, body):
        # Fit after Tk has laid the widget out, so the line count is exact.
        self.after_idle(lambda: self._fit_body(body))

    def _fit_body(self, body):
        if not body.winfo_exists() or not body.winfo_ismapped():
            return
        if body.winfo_width() <= 1:
            return  # still unlaid-out; <Configure> re-runs this at the real width
        counted = body.count("1.0", "end", "displaylines")
        lines = max(1, int(counted[0])) if counted else 1
        if int(body.cget("height")) != lines:
            body.configure(height=lines)

    def _autoscroll(self):
        self.after(50, lambda: self._parent_canvas.yview_moveto(1.0))

    def append_entry(self, speaker, text, is_assistant=False):
        body_color = COLOR_TEXT_PRIMARY
        self._build_bubble(speaker, text, body_color, is_assistant)
        self._autoscroll()

    def add_placeholder(self):
        """Create a JARVIS bubble that streams/reflects in-progress work.

        Returns a handle dict the caller passes back to the update methods.
        """
        row, body = self._build_bubble("JARVIS", "", COLOR_TEXT_SECONDARY, True)
        handle = {"row": row, "label": body}
        self._autoscroll()
        return handle

    def set_activity(self, handle, text):
        """Show an observable activity label (secondary tone)."""
        self._update_bubble(handle, text, COLOR_TEXT_SECONDARY)

    def update_placeholder(self, handle, text):
        """Show streamed content so far (primary tone)."""
        self._update_bubble(handle, text, COLOR_TEXT_PRIMARY)

    def replace_placeholder(self, handle, text):
        """Settle the placeholder into the final reply."""
        self._update_bubble(handle, text, COLOR_TEXT_PRIMARY)

    def remove_placeholder(self, handle):
        row = handle.get("row")
        if row is not None and row.winfo_exists():
            row.destroy()

    def _update_bubble(self, handle, text, color):
        body = handle.get("label")
        if body is not None and body.winfo_exists():
            self._set_body_text(body, text, color)
            self._schedule_fit(body)
            self._autoscroll()
