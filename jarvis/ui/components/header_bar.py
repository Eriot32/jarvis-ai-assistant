"""Header bar: brand monogram and descriptor."""

import customtkinter as ctk

from jarvis.ui.theme import COLOR_CYAN, COLOR_PANEL, COLOR_TEXT_SECONDARY


class HeaderBar(ctk.CTkFrame):
    """Top strip carrying the J.A.R.V.I.S. brand monogram."""

    def __init__(self, master):
        super().__init__(master, fg_color=COLOR_PANEL, corner_radius=18, border_width=0)
        header = self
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
