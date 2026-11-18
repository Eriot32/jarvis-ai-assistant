"""Command bar: push-to-talk, instruction input, send/stop."""

import customtkinter as ctk

from jarvis.ui.theme import (
    COLOR_CRIMSON,
    COLOR_DANGER,
    COLOR_FIELD,
    COLOR_PRIMARY,
    COLOR_PRIMARY_HOVER,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)

_INPUT_FONT = ("Segoe UI", 13)


class CommandBar(ctk.CTkFrame):
    """Bottom bar for entering instructions, sending them, and stopping a run."""

    _PLACEHOLDER = (
        "Enter instruction for JARVIS (e.g. 'open terminal', 'system status', "
        "'search web')..."
    )

    def __init__(self, master, on_submit, on_stop, on_ptt):
        super().__init__(master, fg_color="transparent", corner_radius=16, border_width=0)
        self._on_submit = on_submit
        self._on_stop = on_stop
        self._running = False
        self._placeholder_active = True

        bar = self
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
            command=on_ptt
        )
        self.btn_ptt.pack(side="left", padx=(12, 6), pady=10)

        # Input Prompt Field (multiline: Enter sends, Shift+Enter breaks a line)
        self.txt_command = ctk.CTkTextbox(
            bar,
            height=58,
            font=ctk.CTkFont(family="Segoe UI", size=13),
            fg_color=COLOR_FIELD,
            text_color=COLOR_TEXT_SECONDARY,
            border_width=0,
            corner_radius=12,
            wrap="word",
            activate_scrollbars=False
        )
        self.txt_command.pack(side="left", fill="x", expand=True, padx=6, pady=10)
        self.txt_command.insert("1.0", self._PLACEHOLDER)
        self.txt_command.bind("<Return>", self._handle_return)
        self.txt_command.bind("<Shift-Return>", self._handle_shift_return)
        self.txt_command.bind("<FocusIn>", self._handle_focus_in)
        self.txt_command.bind("<FocusOut>", self._handle_focus_out)

        # Send/Stop Action: one button that morphs while a request runs.
        self.btn_submit = ctk.CTkButton(
            bar,
            text="Send",
            font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
            fg_color=COLOR_PRIMARY,
            hover_color=COLOR_PRIMARY_HOVER,
            text_color=COLOR_TEXT_PRIMARY,
            width=105,
            height=42,
            corner_radius=12,
            command=self._route_action
        )
        self.btn_submit.pack(side="right", padx=(6, 12), pady=10)

    # -- input helpers ----------------------------------------------------

    def get_input(self):
        """Typed instruction text; empty while the placeholder is showing."""
        if self._placeholder_active:
            return ""
        return self.txt_command.get("1.0", "end-1c").strip()

    def set_text(self, text):
        self.txt_command.delete("1.0", "end")
        if text:
            self._placeholder_active = False
            self.txt_command.configure(text_color=COLOR_TEXT_PRIMARY)
            self.txt_command.insert("1.0", text)
        else:
            self._reset_placeholder()

    def clear_input(self):
        self.set_text("")

    # -- send/stop lifecycle ----------------------------------------------

    def set_running(self, running):
        """Morph the single action button between Send and ■ Stop."""
        self._running = bool(running)
        if self._running:
            self.btn_submit.configure(
                text="■ Stop",
                fg_color=COLOR_DANGER,
                hover_color=COLOR_CRIMSON
            )
        else:
            self.btn_submit.configure(
                text="Send",
                fg_color=COLOR_PRIMARY,
                hover_color=COLOR_PRIMARY_HOVER
            )

    def _route_action(self):
        if self._running:
            self._on_stop()
        else:
            self._on_submit()

    # -- input event handlers ---------------------------------------------

    def _handle_return(self, _event):
        if not self._running:
            self._route_action()
        return "break"

    def _handle_shift_return(self, _event):
        self.txt_command.insert("insert", "\n")
        return "break"

    def _handle_focus_in(self, _event):
        if self._placeholder_active:
            self.txt_command.delete("1.0", "end")
            self._placeholder_active = False
            self.txt_command.configure(text_color=COLOR_TEXT_PRIMARY)

    def _handle_focus_out(self, _event):
        if self.txt_command.get("1.0", "end-1c").strip():
            self._placeholder_active = False
        elif not self._placeholder_active:
            self._reset_placeholder()

    def _reset_placeholder(self):
        self.txt_command.delete("1.0", "end")
        self._placeholder_active = True
        self.txt_command.configure(text_color=COLOR_TEXT_SECONDARY)
        self.txt_command.insert("1.0", self._PLACEHOLDER)
