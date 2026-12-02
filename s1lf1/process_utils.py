"""Helpers for starting child processes without flashing console windows."""

import subprocess
import sys


def hidden_process_kwargs():
    """Return subprocess kwargs that keep a console child window hidden.

    A windowed (``console=False``) build has no console of its own, so a
    console-subsystem child such as ffmpeg or PowerShell would otherwise get
    a fresh visible console. ``SW_HIDE`` alone is not enough because Windows
    Terminal can ignore it, so ``CREATE_NO_WINDOW`` is the real guard.
    """
    if sys.platform != 'win32':
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return {
        'startupinfo': startupinfo,
        'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    }
