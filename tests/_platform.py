
"""Small platform shims used by tests that run outside Windows."""
import sys
import types


def ensure_winreg_stub():
    """Allow importing Jarvis app discovery code on non-Windows hosts."""
    if sys.platform == "win32" or "winreg" in sys.modules:
        return

    winreg_stub = types.ModuleType("winreg")
    winreg_stub.HKEY_CURRENT_USER = 1
    winreg_stub.HKEY_LOCAL_MACHINE = 2
    winreg_stub.OpenKey = lambda *args, **kwargs: (_ for _ in ()).throw(
        OSError("registry unavailable")
    )
    winreg_stub.QueryInfoKey = lambda *args, **kwargs: (0, 0, 0)
    winreg_stub.EnumKey = lambda *args, **kwargs: ""
    winreg_stub.QueryValue = lambda *args, **kwargs: ""
    sys.modules["winreg"] = winreg_stub
