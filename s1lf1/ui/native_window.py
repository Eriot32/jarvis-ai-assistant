"""Native Win32 & DWM frameless window controller for S1LF1 (Approach C).

Transforms the primary PyWebView WinForms/WebView2 window into a borderless,
custom-title-bar desktop window while preserving:
- WS_THICKFRAME | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
- All 8 native resize directions (HTLEFT, HTRIGHT, HTTOP, HTBOTTOM, corners)
- WebView2 native caption dragging (IsNonClientRegionSupportEnabled + app-region: drag)
- Windows 11 Snap Layouts (Win+Z and HTMAXBUTTON hover/click forwarding)
- Windows 11 DWM Desktop Acrylic, rounded corners (DWMWCP_ROUND), and drop shadow
- Multi-monitor per-window DPI scaling and clean WndProc attach/detach lifecycle
"""

import ctypes
from ctypes import wintypes
import logging
import os
import threading

logger = logging.getLogger('s1lf1.ui.native_window')

# Win32 Window Styles & Indices
GWL_STYLE = -16
GWLP_WNDPROC = -4
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000

# Win32 Window Messages
WM_CREATE = 0x0001
WM_DESTROY = 0x0002
WM_SIZE = 0x0005
WM_ACTIVATE = 0x0006
WM_CLOSE = 0x0010
WM_GETMINMAXINFO = 0x0024
WM_NCDESTROY = 0x0082
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCMOUSEMOVE = 0x00A0
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONUP = 0x00A2
WM_NCLBUTTONDBLCLK = 0x00A3
WM_SYSCOMMAND = 0x0112
WM_PARENTNOTIFY = 0x0210
WM_NCMOUSELEAVE = 0x02A2
WM_DPICHANGED = 0x02E0

# Win32 Hit-Test Codes
HTTRANSPARENT = -1
HTNOWHERE = 0
HTCLIENT = 1
HTCAPTION = 2
HTMINBUTTON = 8
HTMAXBUTTON = 9
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

# ShowWindow & SetWindowPos Constants
SW_MAXIMIZE = 3
SW_MINIMIZE = 6
SW_RESTORE = 9
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020

# System Metrics
SM_CXSIZEFRAME = 32
SM_CYSIZEFRAME = 33
SM_CXPADDEDBORDER = 92

# TrackMouseEvent Constants
TME_LEAVE = 0x00000002
TME_NONCLIENT = 0x00000010

# DWM Attributes
DWMWA_CAPTION_BUTTON_BOUNDS = 5
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWCP_ROUND = 2

# UXTheme Non-Client Attributes
WTA_NONCLIENT = 1
WTNCA_NODRAWCAPTION = 0x00000001
WTNCA_NODRAWICON = 0x00000002
WTNCA_NOSYSMENU = 0x00000004
WTNCA_NOMIRRORHELP = 0x00000008
WTNCA_VALIDBITS = 0x0000000F


class WTA_OPTIONS(ctypes.Structure):
    _fields_ = [
        ('dwFlags', wintypes.DWORD),
        ('dwMask', wintypes.DWORD),
    ]


class POINT(ctypes.Structure):
    _fields_ = [('x', wintypes.LONG), ('y', wintypes.LONG)]


class NCCALCSIZE_PARAMS(ctypes.Structure):
    _fields_ = [('rgrc', wintypes.RECT * 3), ('lppos', ctypes.c_void_p)]


class TRACKMOUSEEVENT(ctypes.Structure):
    _fields_ = [
        ('cbSize', wintypes.DWORD),
        ('dwFlags', wintypes.DWORD),
        ('hwndTrack', wintypes.HWND),
        ('dwHoverTime', wintypes.DWORD),
    ]


WNDPROC = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t,
    wintypes.HWND,
    wintypes.UINT,
    wintypes.WPARAM,
    wintypes.LPARAM,
)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

try:
    _user32 = ctypes.windll.user32
    _dwmapi = ctypes.windll.dwmapi
    _uxtheme = ctypes.windll.uxtheme

    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    _user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    _user32.CallWindowProcW.argtypes = [
        ctypes.c_void_p,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.CallWindowProcW.restype = ctypes.c_ssize_t
    _user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.DefWindowProcW.restype = ctypes.c_ssize_t
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumChildWindows.restype = wintypes.BOOL
    _uxtheme.SetWindowThemeAttribute.argtypes = [
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _uxtheme.SetWindowThemeAttribute.restype = ctypes.c_long
except Exception:
    _user32 = None
    _dwmapi = None
    _uxtheme = None


def compute_frameless_style(style: int) -> int:
    """Preserve WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX while clearing WS_SYSMENU.

    On Windows 11, keeping WS_SYSMENU causes DWM to reserve DWMWA_CAPTION_BUTTON_BOUNDS
    and composite-paint native Minimize/Maximize/Close glyphs onto the DWM Acrylic backdrop
    behind the translucent WebView2 surface, creating duplicate/ghosted caption icons.
    Clearing WS_SYSMENU suppresses DWM caption glyph painting while keeping all 8 resize
    borders, HTMAXBUTTON (9) Snap Layouts, and native maximize/restore/minimize animations.
    """
    wanted = WS_CAPTION | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
    return (int(style) | wanted) & ~WS_SYSMENU


def pack_lparam_point(x: int, y: int) -> int:
    """Pack signed 16-bit screen (x, y) coordinates into a Win32 LPARAM."""
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def unpack_lparam_point(lparam: int) -> tuple[int, int]:
    """Extract signed 16-bit screen (x, y) coordinates from a Win32 LPARAM."""
    x = ctypes.c_short(lparam & 0xFFFF).value
    y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
    return int(x), int(y)


class NativeWindowController:
    """Manages Win32 non-client framing, hit-testing, and DWM integration for the main window."""

    def __init__(self, on_state_changed=None):
        self._on_state_changed = on_state_changed
        self._lock = threading.RLock()
        self._win = None
        self._form = None
        self._hwnd = 0
        self._webview_hwnd = 0
        self._attached = False
        self._is_maximized = False
        self._max_hovered = False
        self._max_pressed = False
        self._dpi = 96
        self._cx_frame = 8
        self._cy_frame = 8
        self._top_resize_px = 4
        # Cached physical client coordinates of the custom HTML maximize button: (left, top, right, bottom)
        self._max_btn_rect: tuple[int, int, int, int] | None = None
        # Strong references to installed WndProcs: hwnd -> (WNDPROC_callable, old_wndproc_ptr)
        self._subclassed_hwnds: dict[int, tuple[object, int]] = {}
        self._rescan_pending = False

        # Non-blocking background state dispatcher (prevents WinForms UI STA self-deadlock
        # when PyWebView evaluate_js() schedules continuations back onto the UI thread)
        self._state_cv = threading.Condition(threading.Lock())
        self._pending_state: dict[str, object] = {}
        self._last_dispatched_state: dict[str, object] = {}
        self._dispatch_in_flight = False
        self._dispatcher_stopping = False
        self._dispatcher_thread: threading.Thread | None = None
        self._coalesce_window_sec = 0.004

        # Injectable providers for deterministic unit testing without a live HWND
        self._win_rect_provider = self._default_win_rect
        self._client_rect_provider = self._default_client_rect
        self._screen_to_client_provider = self._default_screen_to_client
        self._is_zoomed_provider = self._default_is_zoomed
        self._call_old_proc = self._default_call_old_proc

    # ------------------------------------------------------------------
    # Low-level Win32 providers
    # ------------------------------------------------------------------

    @staticmethod
    def _default_win_rect(hwnd: int) -> tuple[int, int, int, int]:
        if _user32 is None or not hwnd:
            return (0, 0, 0, 0)
        rect = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

    @staticmethod
    def _default_client_rect(hwnd: int) -> tuple[int, int, int, int]:
        if _user32 is None or not hwnd:
            return (0, 0, 0, 0)
        rect = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(rect))
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

    def _default_screen_to_client(self, hwnd: int, sx: int, sy: int) -> tuple[int, int]:
        if _user32 is None or not hwnd:
            return (sx, sy)
        target_hwnd = self._webview_hwnd if (self._webview_hwnd and _user32.IsWindow(self._webview_hwnd)) else hwnd
        pt = POINT(int(sx), int(sy))
        _user32.ScreenToClient(target_hwnd, ctypes.byref(pt))
        return (int(pt.x), int(pt.y))

    @staticmethod
    def _default_is_zoomed(hwnd: int) -> bool:
        if _user32 is None or not hwnd:
            return False
        return bool(_user32.IsZoomed(hwnd))

    @staticmethod
    def _default_call_old_proc(old_ptr: int, hwnd: int, msg: int, wp: int, lp: int) -> int:
        if _user32 is None:
            return 0
        if old_ptr:
            return int(_user32.CallWindowProcW(old_ptr, hwnd, msg, wp, lp))
        return int(_user32.DefWindowProcW(hwnd, msg, wp, lp))

    def _refresh_dpi_metrics(self, hwnd: int, dpi_override: int | None = None) -> None:
        if _user32 is None or not hwnd:
            return
        try:
            dpi = int(dpi_override) if dpi_override else int(_user32.GetDpiForWindow(hwnd) or 96)
        except Exception:
            dpi = 96
        self._dpi = max(96, dpi)
        scale = self._dpi / 96.0
        try:
            if hasattr(_user32, 'GetSystemMetricsForDpi'):
                cx = int(_user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, self._dpi)) + int(
                    _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, self._dpi)
                )
                cy = int(_user32.GetSystemMetricsForDpi(SM_CYSIZEFRAME, self._dpi)) + int(
                    _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, self._dpi)
                )
            else:
                cx = int(_user32.GetSystemMetrics(SM_CXSIZEFRAME)) + int(
                    _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                )
                cy = int(_user32.GetSystemMetrics(SM_CYSIZEFRAME)) + int(
                    _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
                )
        except Exception:
            cx = int(round(8 * scale))
            cy = int(round(8 * scale))
        self._cx_frame = max(4, cx)
        self._cy_frame = max(4, cy)
        self._top_resize_px = max(3, int(round(4 * scale)))

    def _emit_state(self, patch: dict) -> None:
        """Queue a state patch for asynchronous background dispatch (never blocks WndProc/UI thread)."""
        if not patch or self._on_state_changed is None:
            return
        with self._state_cv:
            if self._dispatcher_stopping:
                return
            self._pending_state.update(patch)
            if self._dispatcher_thread is None or not self._dispatcher_thread.is_alive():
                self._dispatcher_thread = threading.Thread(
                    target=self._dispatch_loop,
                    name='S1LF1NativeWindowStateDispatcher',
                    daemon=True,
                )
                self._dispatcher_thread.start()
            self._state_cv.notify_all()

    def _dispatch_loop(self) -> None:
        while True:
            with self._state_cv:
                while not self._pending_state and not self._dispatcher_stopping:
                    self._state_cv.wait()
                if self._dispatcher_stopping:
                    self._pending_state.clear()
                    self._dispatch_in_flight = False
                    self._state_cv.notify_all()
                    return
                if self._coalesce_window_sec > 0:
                    self._state_cv.wait(timeout=self._coalesce_window_sec)
                if self._dispatcher_stopping:
                    self._pending_state.clear()
                    self._dispatch_in_flight = False
                    self._state_cv.notify_all()
                    return
                batch = dict(self._pending_state)
                self._pending_state.clear()
                changed = {
                    k: v
                    for k, v in batch.items()
                    if k not in self._last_dispatched_state or self._last_dispatched_state[k] != v
                }
                if not changed:
                    self._state_cv.notify_all()
                    continue
                self._last_dispatched_state.update(changed)
                self._dispatch_in_flight = True
                cb = self._on_state_changed

            try:
                if cb is not None and not self._dispatcher_stopping:
                    cb(changed)
            except Exception:
                pass
            finally:
                with self._state_cv:
                    self._dispatch_in_flight = False
                    self._state_cv.notify_all()

    def flush_pending_state(self, timeout: float = 1.0) -> bool:
        """Wait until all queued state patches have been dispatched on the background worker."""
        import time

        deadline = time.monotonic() + max(0.0, float(timeout))
        with self._state_cv:
            while (self._pending_state or self._dispatch_in_flight) and not self._dispatcher_stopping:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._state_cv.wait(timeout=remaining)
            return not self._pending_state and not self._dispatch_in_flight

    def _stop_state_dispatcher(self) -> None:
        with self._state_cv:
            self._dispatcher_stopping = True
            self._pending_state.clear()
            self._state_cv.notify_all()

    # ------------------------------------------------------------------
    # Attach / Detach Lifecycle
    # ------------------------------------------------------------------

    def attach(self, win) -> bool:
        """Attach non-client frameless integration to a PyWebView Window."""
        if _user32 is None or win is None:
            return False
        form = getattr(win, 'native', None)
        if form is None:
            return False
        try:
            from System import Action
            import System.Windows.Forms as WinForms
            from Microsoft.Win32 import SystemEvents
        except Exception:
            return False

        with self._state_cv:
            self._dispatcher_stopping = False
            self._pending_state.clear()
            self._last_dispatched_state.clear()

        def _install():
            with self._lock:
                if self._attached:
                    self._enable_webview_non_client_support(form)
                    self._subclass_child_drag_regions()
                    return
                hwnd = int(form.Handle.ToInt32())
                if not hwnd:
                    return
                self._win = win
                self._form = form
                self._hwnd = hwnd
                self._refresh_dpi_metrics(hwnd)

                # Prevent PyWebView's built-in theme listener from overwriting DWMWA_SYSTEMBACKDROP_TYPE
                if hasattr(form, 'on_system_theme_changed'):
                    try:
                        SystemEvents.UserPreferenceChanged -= form.on_system_theme_changed
                    except Exception:
                        pass

                # Preserve WS_THICKFRAME | WS_CAPTION | WS_MINIMIZEBOX | WS_MAXIMIZEBOX and clear WS_SYSMENU
                # so Windows 11 DWM does not composite-paint native caption glyphs behind WebView2.
                style = int(_user32.GetWindowLongW(hwnd, GWL_STYLE))
                new_style = compute_frameless_style(style)
                if new_style != style:
                    _user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)
                self._suppress_native_caption_drawing(hwnd)

                # Enable WebView2 native non-client region support (CSS app-region: drag)
                self._enable_webview_non_client_support(form)

                # Reserve top 4px when unmaximized so BrowserForm directly receives HTTOP/HTTOPLEFT/HTTOPRIGHT
                self._is_maximized = self._is_zoomed_provider(hwnd)
                top_pad = 0 if self._is_maximized else self._top_resize_px
                try:
                    form.Padding = WinForms.Padding(0, top_pad, 0, 0)
                except Exception:
                    pass

                # Subclass top-level BrowserForm WndProc
                self._subclass_hwnd(hwnd, self._handle_top_message)

                # Request Windows 11 native rounded corners (DWMWCP_ROUND = 2)
                if _dwmapi is not None:
                    try:
                        dark = ctypes.c_int(1)
                        corners = ctypes.c_int(DWMWCP_ROUND)
                        _dwmapi.DwmSetWindowAttribute(
                            hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), 4
                        )
                        _dwmapi.DwmSetWindowAttribute(
                            hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corners), 4
                        )
                    except Exception:
                        pass

                # Force Windows to recalculate WM_NCCALCSIZE immediately
                _user32.SetWindowPos(
                    hwnd,
                    0,
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
                )
                self._subclass_child_drag_regions()
                self._attached = True

        try:
            if getattr(form, 'InvokeRequired', False):
                form.Invoke(Action(_install))
            else:
                _install()
            return self._attached
        except Exception as exc:
            logger.debug('Could not attach NativeWindowController: %s', exc)
            return False

    @staticmethod
    def _suppress_native_caption_drawing(hwnd: int) -> None:
        if _uxtheme is None or not hwnd:
            return
        try:
            flags = WTNCA_NODRAWCAPTION | WTNCA_NODRAWICON | WTNCA_NOSYSMENU | WTNCA_NOMIRRORHELP
            opts = WTA_OPTIONS(flags, WTNCA_VALIDBITS)
            _uxtheme.SetWindowThemeAttribute(
                hwnd, WTA_NONCLIENT, ctypes.byref(opts), ctypes.sizeof(opts)
            )
        except Exception:
            pass

    def _enable_webview_non_client_support(self, form) -> None:
        try:
            wv = getattr(getattr(form, 'browser', None), 'webview', None)
            if wv is None:
                return
            try:
                self._webview_hwnd = int(wv.Handle.ToInt32())
            except Exception:
                self._webview_hwnd = 0
            core = getattr(wv, 'CoreWebView2', None)
            if core is not None and hasattr(core.Settings, 'IsNonClientRegionSupportEnabled'):
                core.Settings.IsNonClientRegionSupportEnabled = True

            def _on_ready(sender, args):
                try:
                    if args.IsSuccess and hasattr(
                        sender.CoreWebView2.Settings, 'IsNonClientRegionSupportEnabled'
                    ):
                        sender.CoreWebView2.Settings.IsNonClientRegionSupportEnabled = True
                except Exception:
                    pass
                if getattr(args, 'IsSuccess', False):
                    self._schedule_child_rescan()

            wv.CoreWebView2InitializationCompleted += _on_ready
        except Exception as exc:
            logger.debug('Could not set IsNonClientRegionSupportEnabled: %s', exc)

    def _schedule_child_rescan(self) -> None:
        """Coalesce a WebView2 child-HWND rescan onto the UI thread."""
        form = self._form
        if form is None or _user32 is None:
            return
        with self._lock:
            if self._rescan_pending:
                return
            self._rescan_pending = True

        def _run():
            with self._lock:
                self._rescan_pending = False
                if not self._attached:
                    return
            self._subclass_child_drag_regions()

        try:
            from System import Action

            if getattr(form, 'IsDisposed', False):
                with self._lock:
                    self._rescan_pending = False
                return
            form.BeginInvoke(Action(_run))
        except Exception:
            with self._lock:
                self._rescan_pending = False
            self._subclass_child_drag_regions()

    def _subclass_hwnd(self, hwnd: int, handler) -> None:
        if _user32 is None or not hwnd or hwnd in self._subclassed_hwnds:
            return

        def _proc(h, msg, wp, lp):
            try:
                return int(handler(int(h), int(msg), int(wp), int(lp)))
            except Exception:
                old = self._subclassed_hwnds.get(int(h), (None, 0))[1]
                return self._call_old_proc(old, int(h), int(msg), int(wp), int(lp))

        c_proc = WNDPROC(_proc)
        old_ptr = int(
            _user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(c_proc, ctypes.c_void_p)) or 0
        )
        if old_ptr:
            self._subclassed_hwnds[hwnd] = (c_proc, old_ptr)

    def _subclass_child_drag_regions(self) -> None:
        """Idempotently subclass in-process Chrome_WidgetWin_0 child HWNDs for HTMAXBUTTON and top-resize."""
        if _user32 is None or not self._hwnd:
            return
        my_pid = os.getpid()

        # Drop entries for child HWNDs WebView2 destroyed; keeping them would make
        # the idempotency check skip a recreated window that reused the handle.
        with self._lock:
            dead = [
                h for h in self._subclassed_hwnds
                if h != self._hwnd and not _user32.IsWindow(h)
            ]
            for h in dead:
                self._subclassed_hwnds.pop(h, None)

        def _enum_cb(ch, _):
            ch_int = int(ch)
            if ch_int in self._subclassed_hwnds:
                return True
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(ch_int, ctypes.byref(pid))
            if int(pid.value) != my_pid:
                return True
            buf = ctypes.create_unicode_buffer(128)
            _user32.GetClassNameW(ch_int, buf, 128)
            if buf.value == 'Chrome_WidgetWin_0':
                self._subclass_hwnd(ch_int, self._handle_child_message)
            return True

        try:
            _user32.EnumChildWindows(self._hwnd, WNDENUMPROC(_enum_cb), 0)
        except Exception:
            pass

    def detach(self) -> None:
        """Cancel pending state notifications, restore original WndProcs, and release callbacks."""
        self._stop_state_dispatcher()
        with self._lock:
            self._rescan_pending = False
            if not self._subclassed_hwnds:
                self._attached = False
                return
            items = list(self._subclassed_hwnds.items())
            self._subclassed_hwnds.clear()
            self._attached = False

        if _user32 is not None:
            for hwnd, (_c_proc, old_ptr) in reversed(items):
                try:
                    if old_ptr and _user32.IsWindow(hwnd):
                        _user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.c_void_p(old_ptr))
                except Exception:
                    pass

    # ------------------------------------------------------------------
    # Win32 Message Handlers
    # ------------------------------------------------------------------

    def _in_max_button(self, hwnd: int, screen_x: int, screen_y: int) -> bool:
        rect = self._max_btn_rect
        if rect is None or not hwnd:
            return False
        cx, cy = self._screen_to_client_provider(hwnd, screen_x, screen_y)
        left, top, right, bottom = rect
        return left <= cx <= right and top <= cy <= bottom

    def _handle_top_message(self, hwnd: int, msg: int, wp: int, lp: int) -> int:
        old_ptr = self._subclassed_hwnds.get(hwnd, (None, 0))[1]

        if msg == WM_NCCALCSIZE and wp:
            params = ctypes.cast(lp, ctypes.POINTER(NCCALCSIZE_PARAMS)).contents
            top_before = int(params.rgrc[0].top)
            res = self._call_old_proc(old_ptr, hwnd, msg, wp, lp)
            is_zoomed = self._is_zoomed_provider(hwnd)
            # Remove 100% of the 31px top title bar when normal; inset by cy_frame when maximized
            params.rgrc[0].top = top_before + (self._cy_frame if is_zoomed else 0)
            return int(res)

        if msg == WM_NCHITTEST:
            res = self._call_old_proc(old_ptr, hwnd, msg, wp, lp)
            if res == HTCLIENT:
                sx, sy = unpack_lparam_point(lp)
                if not self._is_zoomed_provider(hwnd):
                    wl, wt, wr, _wb = self._win_rect_provider(hwnd)
                    if sy < wt + self._cy_frame:
                        if sx < wl + self._cx_frame * 2:
                            return HTTOPLEFT
                        if sx >= wr - self._cx_frame * 2:
                            return HTTOPRIGHT
                        return HTTOP
                if self._in_max_button(hwnd, sx, sy):
                    return HTMAXBUTTON
            return int(res)

        if msg in (WM_NCMOUSEMOVE, WM_NCMOUSELEAVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP):
            intercepted = self._handle_max_button_nc_mouse(hwnd, msg, wp)
            if intercepted is not None:
                return intercepted
            return self._call_old_proc(old_ptr, hwnd, msg, wp, lp)

        if msg == WM_SIZE:
            res = self._call_old_proc(old_ptr, hwnd, msg, wp, lp)
            now_max = self._is_zoomed_provider(hwnd)
            if now_max != self._is_maximized:
                self._is_maximized = now_max
                self._sync_top_padding(now_max)
                self._emit_state({'maximized': now_max})
            return int(res)

        if msg == WM_PARENTNOTIFY:
            event = int(wp) & 0xFFFF
            if event == WM_DESTROY:
                with self._lock:
                    self._subclassed_hwnds.pop(int(lp), None)
            if event in (WM_CREATE, WM_DESTROY):
                self._schedule_child_rescan()
            return self._call_old_proc(old_ptr, hwnd, msg, wp, lp)

        if msg == WM_ACTIVATE:
            # WebView2 may recreate its Chrome_WidgetWin_0 child while the window
            # is inactive; refresh the subclass set before the user interacts.
            self._schedule_child_rescan()
            return self._call_old_proc(old_ptr, hwnd, msg, wp, lp)

        if msg == WM_DPICHANGED:
            new_dpi = int(wp & 0xFFFF)
            self._refresh_dpi_metrics(hwnd, dpi_override=new_dpi)
            self._sync_top_padding(self._is_maximized)
            return self._call_old_proc(old_ptr, hwnd, msg, wp, lp)

        if msg == WM_NCDESTROY:
            res = self._call_old_proc(old_ptr, hwnd, msg, wp, lp)
            self.detach()
            return int(res)

        return self._call_old_proc(old_ptr, hwnd, msg, wp, lp)

    def _handle_max_button_nc_mouse(self, target_hwnd: int, msg: int, wp: int) -> int | None:
        if msg == WM_NCMOUSEMOVE:
            is_max_ht = wp == HTMAXBUTTON
            if is_max_ht != self._max_hovered:
                self._max_hovered = is_max_ht
                self._emit_state({'maxHover': is_max_ht})
            if is_max_ht and _user32 is not None and target_hwnd:
                try:
                    cur = POINT()
                    if _user32.GetCursorPos(ctypes.byref(cur)) and self._in_max_button(
                        self._hwnd or target_hwnd, int(cur.x), int(cur.y)
                    ):
                        tme = TRACKMOUSEEVENT(
                            ctypes.sizeof(TRACKMOUSEEVENT),
                            TME_LEAVE | TME_NONCLIENT,
                            target_hwnd,
                            0,
                        )
                        _user32.TrackMouseEvent(ctypes.byref(tme))
                except Exception:
                    pass
            return None

        if msg == WM_NCMOUSELEAVE:
            if self._max_hovered or self._max_pressed:
                self._max_hovered = False
                self._max_pressed = False
                self._emit_state({'maxHover': False})
            return None

        if msg == WM_NCLBUTTONDOWN and wp == HTMAXBUTTON:
            self._max_pressed = True
            return 0

        if msg == WM_NCLBUTTONUP and wp == HTMAXBUTTON:
            self._max_pressed = False
            self.toggle_maximize()
            return 0

        return None

    def _handle_child_message(self, child_hwnd: int, msg: int, wp: int, lp: int) -> int:
        old_ptr = self._subclassed_hwnds.get(child_hwnd, (None, 0))[1]
        if msg == WM_NCHITTEST and self._hwnd:
            sx, sy = unpack_lparam_point(lp)
            if not self._is_zoomed_provider(self._hwnd):
                _wl, wt, _wr, _wb = self._win_rect_provider(self._hwnd)
                if sy < wt + self._cy_frame:
                    return HTTRANSPARENT
            if self._in_max_button(self._hwnd, sx, sy):
                return HTMAXBUTTON
        if msg in (WM_NCMOUSEMOVE, WM_NCMOUSELEAVE, WM_NCLBUTTONDOWN, WM_NCLBUTTONUP):
            intercepted = self._handle_max_button_nc_mouse(child_hwnd, msg, wp)
            if intercepted is not None:
                return intercepted
        return self._call_old_proc(old_ptr, child_hwnd, msg, wp, lp)

    def _sync_top_padding(self, is_maximized: bool) -> None:
        form = self._form
        if form is None:
            return
        try:
            import System.Windows.Forms as WinForms
            top_pad = 0 if is_maximized else self._top_resize_px
            form.Padding = WinForms.Padding(0, top_pad, 0, 0)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Window Operations (callable from Python bridge threads)
    # ------------------------------------------------------------------

    def set_max_button_rect(self, rect: dict | None) -> bool:
        """Update cached maximize button bounds (in physical client pixels)."""
        if not isinstance(rect, dict):
            self._max_btn_rect = None
            return False
        try:
            dpr = float(rect.get('dpr') or (self._dpi / 96.0) or 1.0)
            if dpr <= 0:
                dpr = 1.0
            left = int(round(float(rect.get('left', 0)) * dpr))
            top = int(round(float(rect.get('top', 0)) * dpr))
            right = int(round(float(rect.get('right', 0)) * dpr))
            bottom = int(round(float(rect.get('bottom', 0)) * dpr))
        except (TypeError, ValueError):
            return False
        if right <= left or bottom <= top:
            return False
        with self._lock:
            self._max_btn_rect = (left, top, right, bottom)
        if self._attached and self._form is not None:
            try:
                from System import Action
                if getattr(self._form, 'InvokeRequired', False):
                    self._form.Invoke(Action(self._subclass_child_drag_regions))
                else:
                    self._subclass_child_drag_regions()
            except Exception:
                pass
        return True

    def is_maximized(self) -> bool:
        if self._hwnd and _user32 is not None and _user32.IsWindow(self._hwnd):
            self._is_maximized = self._is_zoomed_provider(self._hwnd)
        return bool(self._is_maximized)

    def minimize(self) -> bool:
        if self._hwnd and _user32 is not None and _user32.IsWindow(self._hwnd):
            _user32.ShowWindow(self._hwnd, SW_MINIMIZE)
            return True
        if self._win is not None and hasattr(self._win, 'minimize'):
            try:
                self._win.minimize()
                return True
            except Exception:
                pass
        return True

    def toggle_maximize(self) -> bool:
        if self._hwnd and _user32 is not None and _user32.IsWindow(self._hwnd):
            now_max = self._is_zoomed_provider(self._hwnd)
            _user32.ShowWindow(self._hwnd, SW_RESTORE if now_max else SW_MAXIMIZE)
            self._is_maximized = not now_max
            self._sync_top_padding(self._is_maximized)
            self._emit_state({'maximized': self._is_maximized})
            return self._is_maximized
        # Headless / unit-test fallback
        self._is_maximized = not self._is_maximized
        self._emit_state({'maximized': self._is_maximized})
        return self._is_maximized

    def close(self) -> bool:
        form = self._form
        if form is not None:
            try:
                from System import Action
                if getattr(form, 'InvokeRequired', False):
                    form.Invoke(Action(form.Close))
                else:
                    form.Close()
                return True
            except Exception:
                pass
        if self._win is not None and hasattr(self._win, 'destroy'):
            try:
                self._win.destroy()
                return True
            except Exception:
                pass
        return True
