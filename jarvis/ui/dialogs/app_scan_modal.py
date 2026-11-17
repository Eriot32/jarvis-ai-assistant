"""App catalog scan modal: background scan with live progress and cancel."""

import threading

import customtkinter as ctk

from jarvis.ui.theme import (
    COLOR_CANVAS,
    COLOR_CRIMSON,
    COLOR_CYAN,
    COLOR_EMERALD,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)


def open_app_scan_modal(deck):
    """Background app-catalog scan with live progress and cancel.

    Fast scan takes seconds; the optional deep pass walks Program Files
    with a hard time/app budget and can be cancelled at any time.
    Results land in editable files inside data/.
    """
    from jarvis import app_index

    modal = ctk.CTkToplevel(deck)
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
            deck.speaker.speak_async("App catalog updated, Master.")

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
