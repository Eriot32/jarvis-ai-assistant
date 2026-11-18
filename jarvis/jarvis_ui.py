"""J.A.R.V.I.S. Executive Interface
=================================
Polished, dark-themed command deck for Master.
Includes real-time hardware diagnostics, interactive mic calibration/testing menu,
push-to-talk, dynamic audio waveform meter, and synchronized voice synthesis.

This module is the stable public entry point; the implementation lives in the
``jarvis.ui`` package (see ``jarvis/ui/main_window.py`` and submodules).
"""

from jarvis.ui.main_window import JarvisExecutiveDeck, launch_app, run_executive_deck
from jarvis.ui.webview_app import JarvisBridgeAPI, JarvisWebviewApp, run_webview_app

__all__ = [
    "JarvisExecutiveDeck",
    "JarvisWebviewApp",
    "JarvisBridgeAPI",
    "run_executive_deck",
    "run_webview_app",
    "launch_app",
]


if __name__ == "__main__":
    run_webview_app()
