"""Microphone hardware diagnostic and calibration modal."""

import time

import customtkinter as ctk

from jarvis.config import save_config
from jarvis.voice import MicrophoneManager
from jarvis.ui.theme import (
    COLOR_BORDER,
    COLOR_CARD,
    COLOR_CRIMSON,
    COLOR_CYAN,
    COLOR_EMERALD,
    COLOR_PANEL,
    COLOR_TEXT_PRIMARY,
    COLOR_TEXT_SECONDARY,
)


def open_mic_diagnostic_modal(deck):
    """Opens a dedicated interactive window to test & select microphones."""
    modal = ctk.CTkToplevel(deck)
    modal.title("Microphone Hardware Diagnostic & Calibration")
    modal.geometry("540x480")
    modal.configure(fg_color=COLOR_PANEL)
    modal.grab_set()

    lbl_heading = ctk.CTkLabel(
        modal,
        text="◈ Microphone Calibration Suite",
        font=ctk.CTkFont(family="Segoe UI", size=18, weight="bold"),
        text_color=COLOR_CYAN
    )
    lbl_heading.pack(anchor="w", padx=20, pady=(18, 6))

    lbl_instruct = ctk.CTkLabel(
        modal,
        text="Verify your audio hardware responds properly. Speak into your mic and observe the live meter.",
        font=ctk.CTkFont(family="Segoe UI", size=12),
        text_color=COLOR_TEXT_SECONDARY,
        wraplength=480,
        justify="left"
    )
    lbl_instruct.pack(anchor="w", padx=20, pady=(0, 14))

    # Device Selection Dropdown
    devices = MicrophoneManager.get_input_devices()
    dev_map = {f"#{d['index']} - {d['name']}": d['index'] for d in devices}
    dev_options = list(dev_map.keys()) if dev_map else ["No input devices detected"]

    current_selection = dev_options[0]
    for opt, idx in dev_map.items():
        if idx == deck.mic_manager.device_index:
            current_selection = opt
            break

    lbl_select = ctk.CTkLabel(
        modal,
        text="Select Audio Device:",
        font=ctk.CTkFont(family="Segoe UI", size=12, weight="bold"),
        text_color=COLOR_TEXT_PRIMARY
    )
    lbl_select.pack(anchor="w", padx=20, pady=(4, 2))

    combo_dev = ctk.CTkComboBox(
        modal,
        values=dev_options,
        width=480,
        height=34,
        corner_radius=8,
        fg_color="#0A111E",
        border_color=COLOR_BORDER
    )
    combo_dev.set(current_selection)
    combo_dev.pack(padx=20, pady=(0, 12))

    # Live Diagnostic Gauge
    gauge_box = ctk.CTkFrame(modal, fg_color=COLOR_CARD, corner_radius=10, border_width=1, border_color=COLOR_BORDER)
    gauge_box.pack(fill="x", padx=20, pady=10)

    lbl_gauge_title = ctk.CTkLabel(
        gauge_box,
        text="Live Audio Input Level Meter:",
        font=ctk.CTkFont(family="Segoe UI", size=12),
        text_color=COLOR_TEXT_PRIMARY
    )
    lbl_gauge_title.pack(anchor="w", padx=14, pady=(10, 4))

    gauge_bar = ctk.CTkProgressBar(
        gauge_box,
        width=440,
        height=14,
        corner_radius=7,
        fg_color="#0A111E",
        progress_color=COLOR_EMERALD
    )
    gauge_bar.pack(padx=14, pady=(0, 8))
    gauge_bar.set(0.0)

    lbl_metric = ctk.CTkLabel(
        gauge_box,
        text="RMS: 0.00  |  Peak: 0 / 32767  |  Status: Standby",
        font=ctk.CTkFont(family="Consolas", size=11),
        text_color=COLOR_CYAN
    )
    lbl_metric.pack(anchor="w", padx=14, pady=(0, 10))

    is_testing = [False]

    def _safe_update_ui(prog, status_str):
        try:
            if modal.winfo_exists() and gauge_bar.winfo_exists():
                gauge_bar.set(prog)
                lbl_metric.configure(text=status_str)
        except Exception:
            pass

    def _run_live_monitor():
        while is_testing[0]:
            try:
                if not modal.winfo_exists():
                    break
                selected_text = combo_dev.get()
                chosen_idx = dev_map.get(selected_text, deck.mic_manager.device_index)
                deck.mic_manager.device_index = chosen_idx

                rms, peak, max_val = deck.mic_manager.test_microphone_level(duration=0.20)
                norm_progress = min(1.0, rms / 600.0)

                status_label = "Loud & Clear" if rms > 150 else ("Faint sound detected" if rms > 30 else "Silent / Ambient")
                metric_str = f"RMS: {rms:.2f}  |  Peak: {peak} / 32767  |  Status: {status_label}"
                modal.after(0, lambda p=norm_progress, s=metric_str: _safe_update_ui(p, s))
            except Exception:
                break
            time.sleep(0.04)

    def _toggle_test():
        if is_testing[0]:
            is_testing[0] = False
            btn_start.configure(text="▶ Start Live Ingestion Test", fg_color="#103652")
        else:
            is_testing[0] = True
            btn_start.configure(text="⏹ Stop Test", fg_color=COLOR_CRIMSON)
            t = threading.Thread(target=_run_live_monitor, daemon=True)
            t.start()

    btn_start = ctk.CTkButton(
        modal,
        text="▶ Start Live Ingestion Test",
        font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        fg_color="#103652",
        hover_color="#174E76",
        text_color=COLOR_CYAN,
        height=36,
        corner_radius=8,
        command=_toggle_test
    )
    btn_start.pack(padx=20, pady=8)

    def _apply_device():
        is_testing[0] = False
        selected_text = combo_dev.get()
        chosen_idx = dev_map.get(selected_text, 2)
        deck.mic_manager.device_index = chosen_idx
        deck.config['mic_device_index'] = chosen_idx
        save_config(deck.config)

        try:
            curr_dev = sd.query_devices(chosen_idx)
            deck.lbl_active_device.configure(text=f"Mic Source: #{chosen_idx}: {curr_dev['name']}")
        except:
            pass

        deck.speaker.speak_async("Microphone calibration saved, Master.")
        modal.after(100, modal.destroy)

    btn_apply = ctk.CTkButton(
        modal,
        text="✔ Confirm & Save Active Microphone",
        font=ctk.CTkFont(family="Segoe UI", size=13, weight="bold"),
        fg_color="#0066FF",
        hover_color="#0052CC",
        text_color=COLOR_TEXT_PRIMARY,
        height=36,
        corner_radius=8,
        command=_apply_device
    )
    btn_apply.pack(padx=20, pady=(4, 16))

    def _on_modal_close():
        is_testing[0] = False
        modal.after(100, modal.destroy)

    modal.protocol("WM_DELETE_WINDOW", _on_modal_close)
