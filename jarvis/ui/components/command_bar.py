"""Command bar: push-to-talk, mode selector, instruction input, submit/stop."""

import customtkinter as ctk

from jarvis.ui.theme import COLOR_CRIMSON, COLOR_TEXT_PRIMARY


class CommandBar(ctk.CTkFrame):
    """Bottom bar for entering instructions and switching Chat/Agent mode."""

    def __init__(self, master, on_submit, on_stop, on_ptt):
        super().__init__(master, fg_color="transparent", corner_radius=16, border_width=0)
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
        self.txt_command.bind("<Return>", lambda _: on_submit())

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
            command=on_submit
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
            command=on_stop
        )
