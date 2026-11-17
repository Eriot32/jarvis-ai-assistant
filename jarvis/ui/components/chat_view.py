"""Dialogue archive: the scrollable chat transcript with message bubbles."""

import customtkinter as ctk

from jarvis.ui.theme import COLOR_TEXT_PRIMARY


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

    def append_entry(self, speaker, text, is_assistant=False):
        row = ctk.CTkFrame(self, fg_color="transparent")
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

        self.after(50, lambda: self._parent_canvas.yview_moveto(1.0))
