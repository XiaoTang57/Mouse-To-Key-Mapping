# -*- coding: utf-8 -*-
"""测试探针窗口：记录收到的键盘/鼠标窗口消息到文件，用于验证真实输入链路。"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

LRESULT = ctypes.c_ssize_t
HANDLE = ctypes.c_void_p
HWND = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p
HICON = ctypes.c_void_p
HBRUSH = ctypes.c_void_p
HMENU = ctypes.c_void_p

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_VISIBLE = 0x10000000
WS_EX_TOPMOST = 0x00000008
SW_SHOW = 5
HWND_TOPMOST = HWND(-1)
SWP_SHOWWINDOW = 0x0040

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_TIMER = 0x0113
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_CONTEXTMENU = 0x007B

WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int), ("hInstance", HINSTANCE),
        ("hIcon", HICON), ("hCursor", HANDLE), ("hbrBackground", HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR), ("hIconSm", HICON),
    ]


user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    HWND, HMENU, HINSTANCE, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = HWND
user32.DefWindowProcW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.DestroyWindow.argtypes = [HWND]
user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
user32.UpdateWindow.argtypes = [HWND]
user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetForegroundWindow.argtypes = [HWND]
user32.BringWindowToTop.argtypes = [HWND]
user32.SetFocus.argtypes = [HWND]
user32.SetTimer.argtypes = [HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_size_t
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = HINSTANCE

log_file = None
hwnd_global = None


def log(line: str) -> None:
    if log_file:
        log_file.write(line + "\n")
        log_file.flush()


def wndproc(hwnd, msg, wparam, lparam):
    try:
        if msg == WM_KEYDOWN or msg == WM_SYSKEYDOWN:
            log(f"KEYDOWN vk=0x{int(wparam) & 0xFFFF:02X}")
        elif msg == WM_KEYUP or msg == WM_SYSKEYUP:
            log(f"KEYUP vk=0x{int(wparam) & 0xFFFF:02X}")
        elif msg == WM_LBUTTONDOWN:
            log("LBUTTONDOWN")
        elif msg == WM_LBUTTONUP:
            log("LBUTTONUP")
        elif msg == WM_RBUTTONDOWN:
            log("RBUTTONDOWN")
        elif msg == WM_RBUTTONUP:
            log("RBUTTONUP")
        elif msg == WM_XBUTTONDOWN:
            xb = (int(wparam) >> 16) & 0xFFFF
            log(f"XBUTTON{xb}_DOWN")
        elif msg == WM_XBUTTONUP:
            xb = (int(wparam) >> 16) & 0xFFFF
            log(f"XBUTTON{xb}_UP")
        elif msg == WM_CONTEXTMENU:
            log("CONTEXTMENU")
        elif msg == WM_TIMER:
            user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        elif msg == WM_DESTROY:
            log("DESTROYED")
            user32.PostQuitMessage(0)
            return 0
    except Exception as exc:
        log(f"PROBE_ERROR {exc!r}")
    return user32.DefWindowProcW(hwnd, msg, wparam, lparam)


def main() -> int:
    global log_file, hwnd_global, _proc
    log_path = sys.argv[1]
    duration = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    x, y, w, h = 80, 80, 640, 480
    log_file = open(log_path, "w", encoding="utf-8", buffering=1)

    hinst = kernel32.GetModuleHandleW(None)
    _proc = WNDPROC(wndproc)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = ctypes.cast(_proc, ctypes.c_void_p)
    wc.hInstance = hinst
    wc.hbrBackground = HBRUSH(6)  # COLOR_WINDOW + 1
    wc.lpszClassName = "MoMoTestProbeWindow"
    user32.RegisterClassExW(ctypes.byref(wc))

    hwnd = user32.CreateWindowExW(
        WS_EX_TOPMOST, "MoMoTestProbeWindow", "MoMo_Input_Probe",
        WS_OVERLAPPEDWINDOW | WS_VISIBLE, x, y, w, h, None, None, hinst, None,
    )
    hwnd_global = hwnd
    user32.ShowWindow(hwnd, SW_SHOW)
    user32.UpdateWindow(hwnd)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, x, y, w, h, SWP_SHOWWINDOW)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    user32.SetFocus(hwnd)
    log(f"READY hwnd={int(hwnd)} rect={x},{y},{w},{h}")
    user32.SetTimer(hwnd, 1, duration * 1000, None)

    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    log_file.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())