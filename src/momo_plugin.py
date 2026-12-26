# -*- coding: utf-8 -*-
"""
Mouse-To-Key Mapping 2.0 - 轻量级 Windows 鼠标按键映射工具

映射（映射开启时，可在设置界面自由配置；默认）:
    鼠标左键      -> Space（空格）
    鼠标右键      -> Z
    鼠标侧键 1    -> X   (XBUTTON1)
    鼠标侧键 2    -> C   (XBUTTON2)
每个鼠标按键均可独立绑定 A-Z 或 Space，共 27 个可选按键，配置保存在 config.json。

全局开关:
    F1 按一次开启，再按一次关闭；启动后默认 OFF。

实现要点:
    * WH_MOUSE_LL / WH_KEYBOARD_LL 低级钩子（纯 ctypes，无第三方运行时依赖）
    * 映射开启时在低级钩子中直接拦截鼠标按键消息（返回 1），原生点击/右键菜单不会发生
    * 使用 SendInput 注入键盘按下/抬起；同一键盘按键被多个鼠标按键共用时按引用计数管理
    * 关闭映射、修改配置、退出程序、线程异常时都会释放已注入的按键，防止“粘键”
    * 托盘图标 + 悬浮 HUD + 气泡通知 + 原生 Win32 中文设置窗口
"""

from __future__ import annotations

import atexit
import ctypes
import json
import os
import sys
import threading
import time
from ctypes import wintypes

try:
    from config_store import (
        BUTTON_LABELS,
        BUTTON_ORDER,
        BUTTON_SHORT_LABELS,
        BUTTON_SUBLABELS,
        CONFIG_VERSION,
        DEFAULT_MAPPING,
        TARGET_KEYS,
        ConfigValidationError,
        config_path_for_dir,
        default_mapping,
        format_mapping,
        load_config,
        mapping_summary_zh,
        normalize_mapping,
        save_config,
    )
except ImportError:  # pragma: no cover - 包方式导入
    from .config_store import (  # type: ignore
        BUTTON_LABELS,
        BUTTON_ORDER,
        BUTTON_SHORT_LABELS,
        BUTTON_SUBLABELS,
        CONFIG_VERSION,
        DEFAULT_MAPPING,
        TARGET_KEYS,
        ConfigValidationError,
        config_path_for_dir,
        default_mapping,
        format_mapping,
        load_config,
        mapping_summary_zh,
        normalize_mapping,
        save_config,
    )

APP_NAME = "Mouse-To-Key Mapping"
APP_VERSION = "2.0.0"
APP_TITLE = "Mouse-To-Key Mapping"
APP_DISPLAY_TITLE = "Mouse-To-Key Mapping 设置"
MUTEX_NAME = "Local\\Mouse-To-Key Mapping_SingleInstance_v1"

# ---------------------------------------------------------------------------
# 基础类型
# ---------------------------------------------------------------------------
LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
HANDLE = ctypes.c_void_p
HWND = ctypes.c_void_p
HINSTANCE = ctypes.c_void_p
HICON = ctypes.c_void_p
HCURSOR = ctypes.c_void_p
HBRUSH = ctypes.c_void_p
HMENU = ctypes.c_void_p
HDC = ctypes.c_void_p
HFONT = ctypes.c_void_p
HGDIOBJ = ctypes.c_void_p
HRGN = ctypes.c_void_p
HMODULE = ctypes.c_void_p
HHOOK = ctypes.c_void_p
LPVOID = ctypes.c_void_p

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---------------------------------------------------------------------------
# 常量
# ---------------------------------------------------------------------------
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0

WM_NULL = 0x0000
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_QUERYENDSESSION = 0x0011
WM_ENDSESSION = 0x0016
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_RBUTTONDBLCLK = 0x0206
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_CONTEXTMENU = 0x007B

XBUTTON1 = 0x0001
XBUTTON2 = 0x0002

LLMHF_INJECTED = 0x0001
LLMHF_LOWER_IL_INJECTED = 0x0002
LLKHF_INJECTED = 0x0010
LLKHF_LOWER_IL_INJECTED = 0x0002

VK_F1 = 0x70
KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1
MOMO_KEY_TAG = 0x4D4F4D4F  # 'MOMO'，标记本程序注入的键盘事件

# 窗口 / 托盘消息
WM_APP = 0x8000
WM_APP_TRAY = WM_APP + 1
WM_APP_STATE = WM_APP + 2
WM_APP_EXIT = WM_APP + 3
WM_APP_TOGGLE = WM_APP + 4
WM_APP_QUIT = WM_APP + 5
WM_APP_APPLY_CONFIG = WM_APP + 6
WM_APP_SHOW_SETTINGS = WM_APP + 7

# 标准控件消息
WM_CREATE = 0x0001
WM_PAINT = 0x000F
WM_ERASEBKGND = 0x0014
WM_DRAWITEM = 0x002B
WM_SETFONT = 0x0030
WM_SETICON = 0x0080
WM_COMMAND = 0x0111
WM_CTLCOLORSTATIC = 0x0138
WM_TIMER = 0x0113
BN_CLICKED = 0
CBN_SELCHANGE = 1
BM_CLICK = 0x00F5
CB_ADDSTRING = 0x0143
CB_GETCURSEL = 0x0147
CB_SETCURSEL = 0x014E
CB_RESETCONTENT = 0x014B
CB_SETDROPPEDWIDTH = 0x0160
CB_SETITEMHEIGHT = 0x0153
SS_LEFT = 0x00000000
SS_CENTERIMAGE = 0x00000200
SS_NOPREFIX = 0x00000080
BS_OWNERDRAW = 0x0000000B
CBS_DROPDOWNLIST = 0x0003
CBS_HASSTRINGS = 0x0200
ODS_SELECTED = 0x0001
ODS_DISABLED = 0x0004
ODS_FOCUS = 0x0010
DI_NORMAL = 0x0003
PS_SOLID = 0
NULL_PEN = 8
FW_SEMIBOLD = 600
DT_LEFT = 0x00000000
DT_RIGHT = 0x00000002
DT_EDITCONTROL = 0x00002000
DT_NOPREFIX = 0x00000800
SW_SHOWNORMAL = 1
GA_ROOT = 2

# 设置窗口布局（客户区像素）
SETTINGS_CLASS_NAME = "MoMoPluginSettingsWindow"
SETTINGS_W = 660
SETTINGS_H = 528
SETTINGS_STYLE = 0x00C00000 | 0x00080000 | 0x00020000  # CAPTION | SYSMENU | MINIMIZEBOX
SETTINGS_ROW_Y0 = 130
SETTINGS_ROW_H = 58
SETTINGS_ROW_GAP = 10
SETTINGS_COMBO_X = 414
SETTINGS_COMBO_W = 196

# 控件 ID
IDC_COMBO_BASE = 2001
IDC_COMBO_IDS = {b: IDC_COMBO_BASE + i for i, b in enumerate(BUTTON_ORDER)}
IDC_BIND_BASE = 2101
IDC_BIND_IDS = {b: IDC_BIND_BASE + i for i, b in enumerate(BUTTON_ORDER)}
IDC_ROW_LABEL_BASE = 2201
IDC_ROW_LABEL_IDS = {b: IDC_ROW_LABEL_BASE + i for i, b in enumerate(BUTTON_ORDER)}
IDC_ROW_SUB_BASE = 2211
IDC_ROW_SUB_IDS = {b: IDC_ROW_SUB_BASE + i for i, b in enumerate(BUTTON_ORDER)}
IDC_BTN_SAVE = 2301
IDC_BTN_DEFAULT = 2302
IDC_BTN_EXIT = 2303

CONFIG_PROMPT_TITLE = "Mouse-To-Key Mapping - 配置提示"

# 托盘
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIIF_INFO = 0x00000001
NIIF_NOSOUND = 0x00000010
TRAY_ICON_ID = 1

# 菜单
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
MF_DISABLED = 0x00000002
MF_GRAYED = 0x00000001
TPM_RIGHTBUTTON = 0x0002
TPM_NONOTIFY = 0x0080
TPM_RETURNCMD = 0x0100
CMD_SETTINGS = 1000
CMD_TOGGLE = 1001
CMD_STATUS = 1002
CMD_EXIT = 1003

# 窗口样式
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_TABSTOP = 0x00010000
WS_VSCROLL = 0x00200000
WS_POPUP = 0x80000000
WS_OVERLAPPEDWINDOW = 0x00CF0000
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
LWA_ALPHA = 0x2
HWND_TOPMOST = HWND(-1)

# GDI
DT_CENTER = 0x00000001
DT_VCENTER = 0x00000004
DT_SINGLELINE = 0x00000020
TRANSPARENT = 1
DEFAULT_CHARSET = 1
CLEARTYPE_QUALITY = 5
FW_BOLD = 700

# 图标
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
IDI_APPLICATION = 32512

# 消息框
MB_OK = 0x00000000
MB_ICONINFORMATION = 0x00000040
MB_ICONWARNING = 0x00000030
MB_ICONERROR = 0x00000010
MB_TOPMOST = 0x00040000
MB_SETFOREGROUND = 0x00010000

ERROR_ALREADY_EXISTS = 183

# 钩子防抖参数
F1_REPEAT_GAP = 0.8      # 超过该间隔仍收到重复 KEYDOWN，视为新的一次按下
F1_DEBOUNCE = 0.25       # 两次切换的最小间隔
HUD_TIMER_ID = 1
HUD_W = 392
HUD_H = 58
HUD_SHOW_MS = 1500


def RGB(r: int, g: int, b: int) -> int:
    return r | (g << 8) | (b << 16)


# ---------------------------------------------------------------------------
# 结构体
# ---------------------------------------------------------------------------
class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class PAINTSTRUCT(ctypes.Structure):
    _fields_ = [
        ("hdc", HDC),
        ("fErase", wintypes.BOOL),
        ("rcPaint", RECT),
        ("fRestore", wintypes.BOOL),
        ("fIncUpdate", wintypes.BOOL),
        ("rgbReserved", ctypes.c_byte * 32),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUT_UNION)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", HINSTANCE),
        ("hIcon", HICON),
        ("hCursor", HCURSOR),
        ("hbrBackground", HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", HICON),
    ]


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", HICON),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", HICON),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class DRAWITEMSTRUCT(ctypes.Structure):
    _fields_ = [
        ("CtlType", wintypes.UINT),
        ("CtlID", wintypes.UINT),
        ("itemID", wintypes.UINT),
        ("itemAction", wintypes.UINT),
        ("itemState", wintypes.UINT),
        ("hwndItem", HWND),
        ("hDC", HDC),
        ("rcItem", RECT),
        ("itemData", ULONG_PTR),
    ]


# 设置窗口配色（现代浅色 + 与托盘/HUD 一致的绿色主色）
COLOR_WHITE = RGB(255, 255, 255)
COLOR_TEXT = RGB(15, 23, 42)
COLOR_MUTED = RGB(100, 116, 139)
COLOR_HINT = RGB(148, 163, 184)
COLOR_BORDER = RGB(226, 232, 240)
COLOR_CARD = RGB(248, 250, 252)
COLOR_ACCENT = RGB(22, 163, 74)
COLOR_ACCENT_DARK = RGB(21, 128, 61)
COLOR_ACCENT_TEXT = RGB(21, 128, 61)
COLOR_GRAY_PILL = RGB(100, 116, 139)
COLOR_AMBER = RGB(180, 83, 9)
COLOR_RED = RGB(220, 38, 38)
COLOR_BTN_BORDER = RGB(203, 213, 225)
COLOR_BTN_PRESSED = RGB(241, 245, 249)
COLOR_EXIT_PRESSED = RGB(254, 226, 226)
COLOR_EXIT_TEXT = RGB(71, 85, 105)


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

# ---------------------------------------------------------------------------
# Win32 原型
# ---------------------------------------------------------------------------
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = HMODULE
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.CreateMutexW.argtypes = [LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
kernel32.CreateMutexW.restype = HANDLE
kernel32.CloseHandle.argtypes = [HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = HHOOK
user32.UnhookWindowsHookEx.argtypes = [HHOOK]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wintypes.ATOM
user32.DefWindowProcW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    HWND, HMENU, HINSTANCE, LPVOID,
]
user32.CreateWindowExW.restype = HWND
user32.DestroyWindow.argtypes = [HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.UpdateWindow.argtypes = [HWND]
user32.UpdateWindow.restype = wintypes.BOOL
user32.InvalidateRect.argtypes = [HWND, ctypes.POINTER(RECT), wintypes.BOOL]
user32.InvalidateRect.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL

user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = wintypes.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT

user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.MonitorFromPoint.argtypes = [POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
user32.GetMonitorInfoW.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL

user32.RegisterWindowMessageW = user32.RegisterWindowMessageW
user32.LoadImageW.argtypes = [HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.LoadImageW.restype = HANDLE
user32.LoadIconW.argtypes = [HINSTANCE, LPVOID]
user32.LoadIconW.restype = HICON

user32.CreatePopupMenu.argtypes = []
user32.CreatePopupMenu.restype = HMENU
user32.AppendMenuW.argtypes = [HMENU, wintypes.UINT, ULONG_PTR, wintypes.LPCWSTR]
user32.AppendMenuW.restype = wintypes.BOOL
user32.TrackPopupMenu.argtypes = [HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, HWND, LPVOID]
user32.TrackPopupMenu.restype = wintypes.UINT
user32.DestroyMenu.argtypes = [HMENU]
user32.DestroyMenu.restype = wintypes.BOOL

user32.GetDC.argtypes = [HWND]
user32.GetDC.restype = HDC
user32.ReleaseDC.argtypes = [HWND, HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.BeginPaint.argtypes = [HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.BeginPaint.restype = HDC
user32.EndPaint.argtypes = [HWND, ctypes.POINTER(PAINTSTRUCT)]
user32.EndPaint.restype = wintypes.BOOL
user32.FillRect.argtypes = [HDC, ctypes.POINTER(RECT), HBRUSH]
user32.FillRect.restype = ctypes.c_int
user32.DrawTextW.argtypes = [HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(RECT), wintypes.UINT]
user32.DrawTextW.restype = ctypes.c_int
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
gdi32.CreateSolidBrush.restype = HBRUSH
gdi32.CreateFontW.argtypes = [
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
]
gdi32.CreateFontW.restype = HFONT
gdi32.SelectObject.argtypes = [HDC, HGDIOBJ]
gdi32.SelectObject.restype = HGDIOBJ
gdi32.DeleteObject.argtypes = [HGDIOBJ]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.SetBkMode.argtypes = [HDC, ctypes.c_int]
gdi32.SetBkMode.restype = ctypes.c_int
gdi32.SetTextColor.argtypes = [HDC, wintypes.COLORREF]
gdi32.SetTextColor.restype = wintypes.COLORREF
gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int] * 6
gdi32.CreateRoundRectRgn.restype = HRGN
user32.SetWindowRgn.argtypes = [HWND, HRGN, wintypes.BOOL]
user32.SetWindowRgn.restype = ctypes.c_int
user32.SetLayeredWindowAttributes.argtypes = [HWND, wintypes.COLORREF, ctypes.c_ubyte, wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.SetTimer.argtypes = [HWND, ULONG_PTR, wintypes.UINT, LPVOID]
user32.SetTimer.restype = ULONG_PTR
user32.KillTimer.argtypes = [HWND, ULONG_PTR]
user32.KillTimer.restype = wintypes.BOOL
user32.MessageBoxW.argtypes = [HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
user32.MessageBoxW.restype = ctypes.c_int

user32.SendMessageW.argtypes = [HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = LRESULT
user32.PostQuitMessage.argtypes = [ctypes.c_int]
user32.PostQuitMessage.restype = None
user32.GetDlgItem.argtypes = [HWND, ctypes.c_int]
user32.GetDlgItem.restype = HWND
user32.GetDlgCtrlID.argtypes = [HWND]
user32.GetDlgCtrlID.restype = ctypes.c_int
user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(RECT)]
user32.GetClientRect.restype = wintypes.BOOL
user32.SetWindowTextW.argtypes = [HWND, wintypes.LPCWSTR]
user32.SetWindowTextW.restype = wintypes.BOOL
user32.AdjustWindowRectEx.argtypes = [ctypes.POINTER(RECT), wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
user32.AdjustWindowRectEx.restype = wintypes.BOOL
user32.SetFocus.argtypes = [HWND]
user32.SetFocus.restype = HWND
user32.BringWindowToTop.argtypes = [HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = HWND
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = HWND
user32.GetWindowThreadProcessId.argtypes = [HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.DrawIconEx.argtypes = [HDC, ctypes.c_int, ctypes.c_int, HICON, ctypes.c_int, ctypes.c_int, wintypes.UINT, HBRUSH, wintypes.UINT]
user32.DrawIconEx.restype = wintypes.BOOL
user32.LoadCursorW.argtypes = [HINSTANCE, LPVOID]
user32.LoadCursorW.restype = HCURSOR

gdi32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
gdi32.CreatePen.restype = HGDIOBJ
gdi32.RoundRect.argtypes = [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.RoundRect.restype = wintypes.BOOL
gdi32.GetStockObject.argtypes = [ctypes.c_int]
gdi32.GetStockObject.restype = HGDIOBJ
gdi32.SetBkColor.argtypes = [HDC, wintypes.COLORREF]
gdi32.SetBkColor.restype = wintypes.COLORREF

shell32 = ctypes.WinDLL("shell32", use_last_error=True)
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
shell32.Shell_NotifyIconW.restype = wintypes.BOOL


# ---------------------------------------------------------------------------
# 按键 / 路径工具
# ---------------------------------------------------------------------------
# 键盘目标 -> 虚拟键码（动态映射统一表，不在代码中写死某个鼠标键对应哪个键盘键）
TARGET_VK = {
    key: (0x20 if key == "Space" else ord(key))
    for key in TARGET_KEYS
}
_MOUSE_BUTTON_MSGS = frozenset((
    WM_LBUTTONDOWN, WM_LBUTTONUP, WM_RBUTTONDOWN, WM_RBUTTONUP,
    WM_XBUTTONDOWN, WM_XBUTTONUP,
))

MAIN_CLASS_NAME = "MoMoPluginHiddenWindow"
HUD_CLASS_NAME = "MoMoPluginHudWindow"


def get_resource_dir() -> str:
    """assets 所在目录（兼容 PyInstaller onefile 与源码运行）。"""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_log_path() -> str:
    base = get_app_dir()
    try:
        os.makedirs(os.path.join(base, "logs"), exist_ok=True)
        probe = os.path.join(base, "logs", ".write_test")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("")
        os.remove(probe)
        return os.path.join(base, "logs", "mouse_to_key_mapping.log")
    except Exception:
        fallback = os.path.join(
            os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Mouse-To-Key Mapping"
        )
        try:
            os.makedirs(fallback, exist_ok=True)
        except Exception:
            pass
        return os.path.join(fallback, "mouse_to_key_mapping.log")


def _short_error() -> str:
    err = ctypes.get_last_error()
    try:
        msg = ctypes.FormatError(err).strip()
    except Exception:
        msg = ""
    return f"WinError {err}: {msg}" if msg else f"WinError {err}"


# ---------------------------------------------------------------------------
# 主应用
# ---------------------------------------------------------------------------
class MoMoPluginApp:
    def __init__(self) -> None:
        self.app_dir = get_app_dir()
        self.resource_dir = get_resource_dir()
        self.log_path = get_log_path()
        self.config_path = config_path_for_dir(self.app_dir)
        self._log_lock = threading.Lock()

        # 读取/创建配置：损坏或不可读时自动回退默认，并记录提示信息
        self.mapping, self._config_status, self._config_message = load_config(self.config_path)

        # 仅在自动化测试时通过环境变量放开对注入事件的过滤，正常运行始终为 False
        self._allow_injected = os.environ.get("MOUSE_TO_KEY_MAPPING_ALLOW_INJECTED", "") == "1"

        # 映射状态（只有钩子线程写；UI 线程读取用于菜单/托盘显示）
        self.mapping_on = False

        # 只有钩子线程访问的输入状态：
        #   button_down: 物理按下的鼠标键 -> 按下时锁定的键盘目标
        #   _target_refs: 键盘目标 -> 当前占用它的鼠标键数量（重复绑定冲突安全）
        #   keys_down: 当前被接管、持有引用的鼠标键集合（供调试/自检）
        self.button_down: dict[str, str] = {}
        self.keys_down: set[str] = set()
        self._target_refs: dict[str, int] = {}
        self._f1_held = False
        self._f1_last_event = 0.0
        self._f1_last_toggle = 0.0

        # 配置热更新：UI 线程 -> 钩子线程同步请求
        self._cfg_lock = threading.Lock()
        self._cfg_request: dict | None = None

        # 钩子线程
        self._hook_thread: threading.Thread | None = None
        self._hook_tid: int = 0
        self._hook_ready = threading.Event()
        self._hook_error: str | None = None
        self._mouse_hook: int | None = None
        self._key_hook: int | None = None
        self._mouse_proc_ref = None
        self._key_proc_ref = None
        self._hooks_active = False

        # UI
        self.hwnd = None
        self.hud_hwnd = None
        self._hud_on = False
        self._hud_timer_active = False
        self._tray_added = False
        self._main_proc_ref = None
        self._hud_proc_ref = None
        self._settings_proc_ref = None
        self._settings_hwnd = None
        self._settings_combo: dict[str, int] = {}
        self._settings_bind_label: dict[str, int] = {}
        self._settings_card_ids: set[int] = set()
        self._settings_fonts: dict[str, int] = {}
        self._settings_status_kind = "info"
        self._settings_status_text = "当前配置已加载"
        self._white_brush = None
        self._card_brush = None
        self._msg_taskbar_created = 0
        self._exiting = False
        self._shutdown_done = False
        self._icon_on = None
        self._icon_off = None
        self._icon_app = None
        self._mutex = None
        self._mutex_acquired = False
        self._hud_duration_ms = HUD_SHOW_MS

    # ------------------------------------------------------------------ 日志
    def log(self, message: str) -> None:
        try:
            with self._log_lock:
                if os.path.exists(self.log_path) and os.path.getsize(self.log_path) > 512 * 1024:
                    old = self.log_path + ".old"
                    try:
                        if os.path.exists(old):
                            os.remove(old)
                        os.replace(self.log_path, old)
                    except OSError:
                        pass
                stamp = time.strftime("%Y-%m-%d %H:%M:%S")
                with open(self.log_path, "a", encoding="utf-8") as f:
                    f.write(f"{stamp} [{threading.current_thread().name}] {message}\n")
        except Exception:
            pass

    # -------------------------------------------------------- 键盘注入（钩子线程）
    def send_key_target(self, target: str, down: bool) -> bool:
        """按动态目标键名（A-Z / Space）向系统注入一次键盘按下或抬起。"""
        try:
            vk = TARGET_VK[target]
            scan = user32.MapVirtualKeyW(vk, 0)
            flags = 0 if down else KEYEVENTF_KEYUP
            inp = INPUT()
            inp.type = INPUT_KEYBOARD
            inp.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=MOMO_KEY_TAG)
            ctypes.set_last_error(0)
            sent = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
            if sent != 1:
                self.log(f"SendInput FAILED target={target} vk=0x{vk:02X} down={down} {_short_error()}")
                return False
            return True
        except Exception as exc:  # pragma: no cover - 防御
            self.log(f"send_key_target exception target={target} down={down}: {exc!r}")
            return False

    def release_all_keys(self) -> None:
        """释放所有由本程序按下、尚未抬起的键盘目标（每个目标只发一次 KeyUp）。"""
        if not self._target_refs and not self.button_down and not self.keys_down:
            return
        pending = list(self._target_refs.keys())
        for target in pending:
            self.send_key_target(target, False)
        self._target_refs.clear()
        self.keys_down.clear()
        self.button_down.clear()
        if pending:
            self.log(f"Released held keys: {pending}")

    def apply_mapping_safely(self, new_mapping: dict[str, str], reason: str = "") -> bool:
        """
        在钩子线程内安全切换映射：
        1) 先释放当前所有已注入按键（每个目标一次 KeyUp）
        2) 清空按下状态（之后物理按键抬起会放行原生 Up，不会卡键）
        3) 原子替换映射表，新配置随即生效
        """
        try:
            normalized = normalize_mapping(new_mapping)
        except ConfigValidationError as exc:
            self.log(f"apply_mapping_safely rejected invalid mapping: {exc}")
            return False
        self.release_all_keys()
        self.mapping = normalized
        suffix = f" (reason={reason})" if reason else ""
        self.log(f"Mapping config applied: {format_mapping(self.mapping)}{suffix}")
        return True

    # --------------------------------------------------------- 鼠标消息处理（可单测）
    def handle_mouse_message(self, msg: int, mouse_data: int = 0) -> bool:
        """
        处理一条低级鼠标消息。
        返回 True 表示已拦截（不传给系统）；False 表示放行给原生鼠标。
        仅在 mapping_on 时才会拦截。

        冲突安全：多个鼠标键绑定到同一键盘目标时，对目标做引用计数。
        第一个按下的鼠标键发送 KeyDown，后续相同目标只增加引用（不重复 KeyDown）；
        只有最后一个占用者抬起时才发送 KeyUp。
        """
        if not self.mapping_on:
            return False

        button = None
        is_down = False
        if msg == WM_LBUTTONDOWN:
            button, is_down = "L", True
        elif msg == WM_LBUTTONUP:
            button, is_down = "L", False
        elif msg == WM_RBUTTONDOWN:
            button, is_down = "R", True
        elif msg == WM_RBUTTONUP:
            button, is_down = "R", False
        elif msg == WM_XBUTTONDOWN or msg == WM_XBUTTONUP:
            xbtn = (mouse_data >> 16) & 0xFFFF
            if xbtn == XBUTTON1:
                button = "X1"
            elif xbtn == XBUTTON2:
                button = "X2"
            is_down = msg == WM_XBUTTONDOWN
        if button is None:
            return False

        if is_down:
            # 同一按键的重复 Down（没有对应 Up）不再重复触发
            if button in self.button_down:
                return True
            target = self.mapping.get(button)
            if target not in TARGET_VK:
                return False
            self.button_down[button] = target
            ref = self._target_refs.get(target, 0)
            if ref > 0:
                # 目标键已由其他鼠标键按住：只增加引用，不重复发送 KeyDown
                self._target_refs[target] = ref + 1
                self.keys_down.add(button)
                return True
            if self.send_key_target(target, True):
                self._target_refs[target] = 1
                self.keys_down.add(button)
                return True
            # 注入失败：回滚并放行原生事件，避免按键“死掉”
            self.button_down.pop(button, None)
            return False
        else:
            # 没有记录到由本程序接管的按下（例如开启映射前就已按住），放行抬起
            target = self.button_down.pop(button, None)
            if target is None:
                return False
            self.keys_down.discard(button)
            ref = self._target_refs.get(target, 0)
            if ref <= 1:
                self._target_refs.pop(target, None)
                self.send_key_target(target, False)
            else:
                self._target_refs[target] = ref - 1
            return True

    # --------------------------------------------------------- F1 状态机（可单测）
    def handle_f1_event(self, is_down: bool, now: float | None = None) -> None:
        """处理一次 F1 down/up，内部完成消抖、防重复与状态切换。"""
        if now is None:
            now = time.monotonic()
        if is_down:
            # 按住 F1 时系统会连续发送 KEYDOWN：抬起前的连续 DOWN 一律忽略
            if self._f1_held and (now - self._f1_last_event) <= F1_REPEAT_GAP:
                self._f1_last_event = now
                return
            self._f1_held = True
            self._f1_last_event = now
            # 极短时间内的重复按下（抖动/连点）忽略
            if (now - self._f1_last_toggle) < F1_DEBOUNCE:
                return
            self._f1_last_toggle = now
            self.toggle_mapping("F1")
        else:
            self._f1_held = False
            self._f1_last_event = now

    def toggle_mapping(self, source: str) -> None:
        self.mapping_on = not self.mapping_on
        if not self.mapping_on:
            # 关闭时立刻释放所有已注入的按键，避免 Space/Z/X/C 卡住
            self.release_all_keys()
        state = "ON" if self.mapping_on else "OFF"
        self.log(f"Mapping -> {state} (source={source})")
        ui = self.hwnd
        if ui:
            user32.PostMessageW(ui, WM_APP_STATE, 1 if self.mapping_on else 0, 0)

    # ------------------------------------------------------------ 低级钩子回调
    def _is_own_window_under_cursor(self) -> bool:
        """
        鼠标当前是否位于本程序自己的窗口（设置窗口及其下拉列表等）上。
        使用 GetCursorPos 而非低级钩子的物理坐标，保证在 DPI 缩放环境下与本进程
        WindowFromPoint 使用同一坐标系。
        """
        try:
            cur = POINT()
            if not user32.GetCursorPos(ctypes.byref(cur)):
                return False
            target = user32.WindowFromPoint(cur)
            if not target:
                return False
            pid = wintypes.DWORD(0)
            user32.GetWindowThreadProcessId(target, ctypes.byref(pid))
            return int(pid.value) == os.getpid()
        except Exception:
            return False

    def _mouse_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            # 快速通道：映射关闭或非按键消息（如高频 WM_MOUSEMOVE/滚轮）直接放行，不做结构体转换
            if n_code == HC_ACTION and self.mapping_on and int(w_param) in _MOUSE_BUTTON_MSGS:
                info = ctypes.cast(l_param, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                # 设置窗口打开时，其自身界面内的鼠标操作始终保持原生，即使映射处于 ON 也能正常点击配置
                if self._is_own_window_under_cursor():
                    return user32.CallNextHookEx(None, n_code, w_param, l_param)
                injected = bool(info.flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED))
                if (not injected) or self._allow_injected:
                    if self.handle_mouse_message(int(w_param), int(info.mouseData)):
                        return 1
        except Exception as exc:  # 回调绝不能抛异常
            self.log(f"mouse hook exception: {exc!r}")
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _keyboard_proc(self, n_code: int, w_param: int, l_param: int) -> int:
        try:
            if n_code == HC_ACTION:
                info = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                injected = bool(info.flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED))
                if info.vkCode == VK_F1 and ((not injected) or self._allow_injected):
                    if w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                        self.handle_f1_event(True)
                        return 1  # 吞掉 F1，避免传给浏览器/其他程序
                    if w_param in (WM_KEYUP, WM_SYSKEYUP):
                        self.handle_f1_event(False)
                        return 1
        except Exception as exc:
            self.log(f"keyboard hook exception: {exc!r}")
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    # ---------------------------------------------------------------- 钩子线程
    def _process_apply_config_request(self) -> None:
        with self._cfg_lock:
            req = self._cfg_request
            self._cfg_request = None
        if not req:
            return
        ok = False
        try:
            ok = self.apply_mapping_safely(req.get("mapping", {}), req.get("reason", ""))
        except Exception as exc:
            self.log(f"apply config request exception: {exc!r}")
        finally:
            req["ok"] = bool(ok)
            try:
                req["event"].set()
            except Exception:
                pass

    def _hook_thread_main(self) -> None:
        try:
            self._hook_tid = int(kernel32.GetCurrentThreadId())
            msg = wintypes.MSG()
            # 先创建线程消息队列，保证 PostThreadMessageW 可用
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)

            h_instance = kernel32.GetModuleHandleW(None)
            self._mouse_proc_ref = HOOKPROC(self._mouse_proc)
            self._key_proc_ref = HOOKPROC(self._keyboard_proc)

            ctypes.set_last_error(0)
            self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc_ref, h_instance, 0)
            if not self._mouse_hook:
                err = _short_error()
                self._hook_error = f"安装鼠标低级钩子失败（{err}）"
                self.log(self._hook_error)
                self._hook_ready.set()
                return

            ctypes.set_last_error(0)
            self._key_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._key_proc_ref, h_instance, 0)
            if not self._key_hook:
                err = _short_error()
                self._hook_error = f"安装键盘低级钩子失败（{err}）"
                self.log(self._hook_error)
                user32.UnhookWindowsHookEx(self._mouse_hook)
                self._mouse_hook = None
                self._hook_ready.set()
                return

            self._hooks_active = True
            self.log(f"Hooks installed (hwnd={self.hwnd}, tid={self._hook_tid}, allow_injected={self._allow_injected})")
            self._hook_ready.set()

            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if not msg.hWnd:
                    if msg.message == WM_APP_TOGGLE:
                        self.toggle_mapping("tray")
                    elif msg.message == WM_APP_APPLY_CONFIG:
                        self._process_apply_config_request()
                    elif msg.message == WM_APP_QUIT:
                        break
                else:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
        except Exception as exc:
            self._hook_error = f"钩子线程异常：{exc!r}"
            self.log(self._hook_error)
            self._hook_ready.set()
        finally:
            # 若有等待中的配置热更新请求，通知 UI 线程失败，避免其一直等待
            try:
                with self._cfg_lock:
                    req = self._cfg_request
                    self._cfg_request = None
                if req:
                    req["ok"] = False
                    req["event"].set()
            except Exception:
                pass
            # 无论正常退出还是异常，都先释放按键再卸载钩子
            try:
                self.release_all_keys()
            except Exception:
                pass
            self.mapping_on = False
            if self._mouse_hook:
                user32.UnhookWindowsHookEx(self._mouse_hook)
                self._mouse_hook = None
            if self._key_hook:
                user32.UnhookWindowsHookEx(self._key_hook)
                self._key_hook = None
            self._hooks_active = False
            self.log("Hook thread stopped")

    def _emergency_release(self) -> None:
        """解释器退出时的兜底释放。"""
        try:
            self.release_all_keys()
        except Exception:
            pass

    def _post_toggle(self, source: str = "tray") -> None:
        tid = self._hook_tid
        if tid and self._hook_thread and self._hook_thread.is_alive():
            user32.PostThreadMessageW(tid, WM_APP_TOGGLE, 0, 0)
        else:
            self.log(f"_post_toggle ignored (hook thread not alive, source={source})")

    # ------------------------------------------------------------------ UI 资源
    def _create_ui_brushes(self) -> None:
        if not self._white_brush:
            self._white_brush = gdi32.CreateSolidBrush(COLOR_WHITE)
        if not self._card_brush:
            self._card_brush = gdi32.CreateSolidBrush(COLOR_CARD)

    def _load_icons(self) -> None:
        cx = user32.GetSystemMetrics(49) or 16  # SM_CXSMICON = 49
        cy = user32.GetSystemMetrics(50) or 16  # SM_CYSMICON = 50
        assets = os.path.join(self.resource_dir, "assets")
        on_path = os.path.join(assets, "on.ico")
        off_path = os.path.join(assets, "off.ico")
        app_path = os.path.join(assets, "app.ico")

        self._icon_on = user32.LoadImageW(None, on_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE) if os.path.exists(on_path) else None
        self._icon_off = user32.LoadImageW(None, off_path, IMAGE_ICON, cx, cy, LR_LOADFROMFILE) if os.path.exists(off_path) else None
        self._icon_app = user32.LoadImageW(None, app_path, IMAGE_ICON, 32, 32, LR_LOADFROMFILE) if os.path.exists(app_path) else None
        fallback = user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))
        if not self._icon_on:
            self._icon_on = fallback
        if not self._icon_off:
            self._icon_off = fallback
        if not self._icon_app:
            self._icon_app = fallback

    def _register_window_classes(self) -> None:
        h_instance = kernel32.GetModuleHandleW(None)

        self._main_proc_ref = WNDPROC(self._main_wndproc)
        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.style = 0
        wc.lpfnWndProc = ctypes.cast(self._main_proc_ref, ctypes.c_void_p)
        wc.hInstance = h_instance
        wc.hIcon = self._icon_app
        wc.lpszClassName = MAIN_CLASS_NAME
        if not user32.RegisterClassExW(ctypes.byref(wc)):
            raise OSError(f"RegisterClassExW(main) failed: {_short_error()}")

        self._hud_proc_ref = WNDPROC(self._hud_wndproc)
        hc = WNDCLASSEXW()
        hc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        hc.style = 0
        hc.lpfnWndProc = ctypes.cast(self._hud_proc_ref, ctypes.c_void_p)
        hc.hInstance = h_instance
        hc.lpszClassName = HUD_CLASS_NAME
        if not user32.RegisterClassExW(ctypes.byref(hc)):
            raise OSError(f"RegisterClassExW(hud) failed: {_short_error()}")

        self._settings_proc_ref = WNDPROC(self._settings_wndproc)
        sc = WNDCLASSEXW()
        sc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        sc.style = 0
        sc.lpfnWndProc = ctypes.cast(self._settings_proc_ref, ctypes.c_void_p)
        sc.hInstance = h_instance
        sc.hIcon = self._icon_app
        sc.hIconSm = self._icon_app
        sc.hCursor = user32.LoadCursorW(None, ctypes.c_void_p(32512))  # IDC_ARROW
        sc.hbrBackground = self._white_brush
        sc.lpszClassName = SETTINGS_CLASS_NAME
        if not user32.RegisterClassExW(ctypes.byref(sc)):
            raise OSError(f"RegisterClassExW(settings) failed: {_short_error()}")

    def _create_windows(self) -> None:
        h_instance = kernel32.GetModuleHandleW(None)
        ctypes.set_last_error(0)
        self.hwnd = user32.CreateWindowExW(
            0, MAIN_CLASS_NAME, APP_TITLE, WS_OVERLAPPEDWINDOW,
            0, 0, 0, 0, None, None, h_instance, None,
        )
        if not self.hwnd:
            raise OSError(f"CreateWindowExW(main) failed: {_short_error()}")

        ex_style = (
            WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            | WS_EX_LAYERED | WS_EX_TRANSPARENT
        )
        self.hud_hwnd = user32.CreateWindowExW(
            ex_style, HUD_CLASS_NAME, "Mouse-To-Key Mapping HUD", WS_POPUP,
            -10000, -10000, HUD_W, HUD_H, None, None, h_instance, None,
        )
        if self.hud_hwnd:
            user32.SetLayeredWindowAttributes(self.hud_hwnd, 0, 242, LWA_ALPHA)
            region = gdi32.CreateRoundRectRgn(0, 0, HUD_W + 1, HUD_H + 1, 18, 18)
            if region:
                user32.SetWindowRgn(self.hud_hwnd, region, True)
        else:
            self.log(f"CreateWindowExW(hud) failed (non-fatal): {_short_error()}")

        self._msg_taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self._create_settings_window(h_instance)

    # ============================================================ 设置窗口（纯 Win32）
    def _create_settings_fonts(self) -> None:
        """创建并缓存设置窗口字体（仅首次）。"""
        if self._settings_fonts:
            return

        def make(px: int, weight: int, face: str = "Microsoft YaHei UI") -> int:
            return int(gdi32.CreateFontW(
                -px, 0, 0, 0, weight, 0, 0, 0, DEFAULT_CHARSET,
                0, 0, CLEARTYPE_QUALITY, 0, face,
            ) or 0)

        self._settings_fonts = {
            "title": make(30, FW_BOLD),
            "subtitle": make(14, 400),
            "section": make(13, FW_SEMIBOLD),
            "row": make(16, FW_SEMIBOLD),
            "row_sub": make(11, 400),
            "bind": make(16, FW_BOLD),
            "combo": make(15, 400),
            "button": make(15, FW_SEMIBOLD),
            "status": make(13, FW_SEMIBOLD),
            "hint": make(12, 400),
            "pill": make(15, FW_BOLD),
        }

    def _settings_static(
        self, h_instance, text: str, x: int, y: int, w: int, h: int,
        ctrl_id: int, font_key: str, center_image: bool = True,
    ) -> int:
        style = WS_CHILD | WS_VISIBLE | SS_LEFT | SS_NOPREFIX
        if center_image:
            style |= SS_CENTERIMAGE
        hwnd = user32.CreateWindowExW(
            0, "STATIC", text, style, x, y, w, h,
            self._settings_hwnd, HMENU(ctrl_id), h_instance, None,
        )
        if hwnd:
            user32.SendMessageW(hwnd, WM_SETFONT, self._settings_fonts[font_key], 1)
        return int(hwnd or 0)

    def _create_settings_window(self, h_instance) -> None:
        self._create_ui_brushes()
        self._create_settings_fonts()
        self._settings_card_ids = set(IDC_ROW_LABEL_IDS.values()) | set(IDC_ROW_SUB_IDS.values()) | set(IDC_BIND_IDS.values())

        ctypes.set_last_error(0)
        hwnd = user32.CreateWindowExW(
            0, SETTINGS_CLASS_NAME, APP_DISPLAY_TITLE, SETTINGS_STYLE,
            0, 0, SETTINGS_W, SETTINGS_H, None, None, h_instance, None,
        )
        if not hwnd:
            self.log(f"CreateWindowExW(settings) failed: {_short_error()}")
            self._settings_hwnd = None
            return
        self._settings_hwnd = int(hwnd)

        # 顶部标题区
        self._settings_static(h_instance, "Mouse-To-Key Mapping", 84, 18, 386, 44, 3001, "title", False)
        self._settings_static(
            h_instance, "自定义鼠标按键映射工具 · 后台轻量运行", 84, 58, 380, 26,
            3002, "subtitle",
        )

        # 表头
        self._settings_static(h_instance, "鼠标按键", 48, 102, 180, 22, 3011, "section")
        self._settings_static(h_instance, "当前生效", 258, 102, 130, 22, 3012, "section")
        self._settings_static(h_instance, "修改绑定", 414, 102, 196, 22, 3013, "section")

        # 四行：鼠标按键名称、副标题、当前生效标签、下拉框
        for i, button in enumerate(BUTTON_ORDER):
            y = SETTINGS_ROW_Y0 + i * (SETTINGS_ROW_H + SETTINGS_ROW_GAP)
            self._settings_static(
                h_instance, BUTTON_LABELS[button], 48, y + 8, 190, 24,
                IDC_ROW_LABEL_IDS[button], "row",
            )
            self._settings_static(
                h_instance, BUTTON_SUBLABELS[button], 48, y + 31, 200, 18,
                IDC_ROW_SUB_IDS[button], "row_sub",
            )
            bind_hwnd = self._settings_static(
                h_instance, self.mapping.get(button, "?"), 258, y + 14, 120, 30,
                IDC_BIND_IDS[button], "bind",
            )
            self._settings_bind_label[button] = bind_hwnd

            combo = user32.CreateWindowExW(
                0, "COMBOBOX", "",
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | WS_VSCROLL | CBS_DROPDOWNLIST | CBS_HASSTRINGS,
                SETTINGS_COMBO_X, y + 13, SETTINGS_COMBO_W, 240,
                self._settings_hwnd, HMENU(IDC_COMBO_IDS[button]), h_instance, None,
            )
            if not combo:
                self.log(f"CreateWindowExW(combo {button}) failed: {_short_error()}")
                continue
            combo = int(combo)
            self._settings_combo[button] = combo
            user32.SendMessageW(combo, WM_SETFONT, self._settings_fonts["combo"], 1)
            for target in TARGET_KEYS:
                buf = ctypes.create_unicode_buffer(target)
                user32.SendMessageW(combo, CB_ADDSTRING, 0, ctypes.addressof(buf))
            user32.SendMessageW(combo, CB_SETDROPPEDWIDTH, SETTINGS_COMBO_W, 0)
            idx = TARGET_KEYS.index(self.mapping.get(button, DEFAULT_MAPPING[button]))
            user32.SendMessageW(combo, CB_SETCURSEL, idx, 0)

        # 按钮（自绘：主按钮绿色，次按钮浅色，退出按钮弱化）
        btn_specs = (
            (IDC_BTN_SAVE, "保存配置", 28, 150),
            (IDC_BTN_DEFAULT, "恢复默认配置", 192, 150),
            (IDC_BTN_EXIT, "退出程序", 512, 120),
        )
        for ctrl_id, text, x, w in btn_specs:
            btn = user32.CreateWindowExW(
                0, "BUTTON", text,
                WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW,
                x, 446, w, 46, self._settings_hwnd, HMENU(ctrl_id), h_instance, None,
            )
            if btn:
                user32.SendMessageW(int(btn), WM_SETFONT, self._settings_fonts["button"], 1)

        self._log_settings_layout()

    def _log_settings_layout(self) -> None:
        try:
            ic = user32.SendMessageW(self._settings_hwnd, WM_SETICON, 0, self._icon_app or 0)
            ic2 = user32.SendMessageW(self._settings_hwnd, WM_SETICON, 1, self._icon_app or 0)
            self.log(f"Settings window created (hwnd={self._settings_hwnd}, combos={len(self._settings_combo)})")
            _ = (ic, ic2)
        except Exception as exc:
            self.log(f"settings layout log error: {exc!r}")

    # ------------------------------------------------------ 设置窗口逻辑
    def _set_settings_status(self, kind: str, text: str, invalidate: bool = True) -> None:
        self._settings_status_kind = kind
        self._settings_status_text = text
        if invalidate and self._settings_hwnd:
            user32.InvalidateRect(self._settings_hwnd, None, False)

    def _refresh_binding_labels(self) -> None:
        for button in BUTTON_ORDER:
            label = self._settings_bind_label.get(button)
            if label:
                user32.SetWindowTextW(label, self.mapping.get(button, "?"))
        if self._settings_hwnd:
            user32.InvalidateRect(self._settings_hwnd, None, False)

    def _set_combo_selections(self, mapping: dict[str, str]) -> None:
        for button in BUTTON_ORDER:
            combo = self._settings_combo.get(button)
            if not combo:
                continue
            target = mapping.get(button, DEFAULT_MAPPING[button])
            try:
                idx = TARGET_KEYS.index(target)
            except ValueError:
                idx = TARGET_KEYS.index(DEFAULT_MAPPING[button])
            user32.SendMessageW(combo, CB_SETCURSEL, idx, 0)

    def _read_combo_mapping(self) -> dict[str, str]:
        result: dict[str, str] = {}
        for button in BUTTON_ORDER:
            combo = self._settings_combo.get(button)
            idx = int(user32.SendMessageW(combo, CB_GETCURSEL, 0, 0)) if combo else -1
            if 0 <= idx < len(TARGET_KEYS):
                result[button] = TARGET_KEYS[idx]
            else:
                result[button] = self.mapping.get(button, DEFAULT_MAPPING[button])
        return result

    def _on_combo_changed(self) -> None:
        try:
            pending = self._read_combo_mapping()
        except Exception as exc:
            self.log(f"_on_combo_changed error: {exc!r}")
            return
        if pending != self.mapping:
            self._set_settings_status("dirty", "有未保存的修改，点击「保存配置」后生效")
        else:
            self._set_settings_status("info", "当前配置已加载，修改后请点击「保存配置」")

    def request_apply_mapping(self, new_mapping: dict[str, str], reason: str = "settings") -> bool:
        """UI 线程请求钩子线程安全释放按键并热切换映射，等待确认（最多 1.5 秒）。"""
        try:
            normalized = normalize_mapping(new_mapping)
        except ConfigValidationError as exc:
            self.log(f"request_apply_mapping invalid: {exc}")
            return False
        thread = self._hook_thread
        tid = self._hook_tid
        if not (thread and thread.is_alive() and tid):
            # 没有钩子线程（如纯逻辑环境）时仅更新内存映射
            self.mapping = normalized
            return True

        req = {
            "mapping": normalized,
            "reason": reason,
            "event": threading.Event(),
            "ok": False,
        }
        with self._cfg_lock:
            self._cfg_request = req
        ok_post = bool(user32.PostThreadMessageW(tid, WM_APP_APPLY_CONFIG, 0, 0))
        if not ok_post:
            with self._cfg_lock:
                if self._cfg_request is req:
                    self._cfg_request = None
            self.log(f"request_apply_mapping PostThreadMessage failed: {_short_error()}")
            return False
        if not req["event"].wait(1.5):
            self.log("request_apply_mapping timeout waiting hook thread")
            return False
        return bool(req["ok"])

    def _on_save_clicked(self) -> None:
        if self._exiting:
            return
        new_mapping = normalize_mapping(self._read_combo_mapping())
        ok, err = save_config(new_mapping, self.config_path)
        if not ok:
            self.log(f"Config save FAILED: {err}")
            self._set_settings_status("error", f"保存失败：{err}")
            user32.MessageBoxW(
                self._settings_hwnd,
                f"无法保存配置文件：\n{err}\n\n原配置保持不变，请检查 D:\\MoMo_Plugin 目录写入权限。",
                APP_NAME,
                MB_OK | MB_ICONERROR | MB_TOPMOST,
            )
            return
        applied = self.request_apply_mapping(new_mapping, "settings_save")
        self.mapping = normalize_mapping(new_mapping)
        self._refresh_binding_labels()
        stamp = time.strftime("%H:%M:%S")
        self.log(f"Config saved: {format_mapping(self.mapping)} (applied={applied})")
        if applied:
            self._set_settings_status("ok", f"配置已保存并立即生效（{stamp}）")
        else:
            self._set_settings_status("error", f"已保存到文件，但实时应用超时（{stamp}），请重启程序")
            user32.MessageBoxW(
                self._settings_hwnd,
                "配置已写入 config.json，但应用到输入钩子时超时。\n\n请退出并重新启动 Mouse-To-Key Mapping。",
                APP_NAME,
                MB_OK | MB_ICONERROR | MB_TOPMOST,
            )

    def _on_restore_defaults_clicked(self) -> None:
        if self._exiting:
            return
        new_mapping = default_mapping()
        ok, err = save_config(new_mapping, self.config_path)
        if not ok:
            self.log(f"Config restore defaults FAILED: {err}")
            self._set_settings_status("error", f"恢复默认失败：{err}")
            user32.MessageBoxW(
                self._settings_hwnd,
                f"无法写入默认配置：\n{err}\n\n原配置保持不变，请检查 D:\\MoMo_Plugin 目录写入权限。",
                APP_NAME,
                MB_OK | MB_ICONERROR | MB_TOPMOST,
            )
            return
        applied = self.request_apply_mapping(new_mapping, "settings_restore_defaults")
        self.mapping = normalize_mapping(new_mapping)
        self._set_combo_selections(self.mapping)
        self._refresh_binding_labels()
        stamp = time.strftime("%H:%M:%S")
        self.log(f"Config restored to defaults: {format_mapping(self.mapping)} (applied={applied})")
        if applied:
            self._set_settings_status("ok", f"已恢复默认配置并立即生效（{stamp}）")
        else:
            self._set_settings_status("error", "已写入默认配置，但实时应用超时，请重启程序")

    def _on_exit_clicked(self) -> None:
        self.log("Exit requested from settings window")
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_APP_EXIT, 0, 0)

    def _show_settings(self, reset_values: bool = True) -> None:
        hwnd = self._settings_hwnd
        if not hwnd or self._exiting:
            return
        if reset_values:
            self._set_combo_selections(self.mapping)
            self._refresh_binding_labels()
            self._set_settings_status("info", "当前配置已加载，修改后请点击「保存配置」", invalidate=False)

        outer = RECT(0, 0, SETTINGS_W, SETTINGS_H)
        user32.AdjustWindowRectEx(ctypes.byref(outer), SETTINGS_STYLE, False, 0)
        ow = outer.right - outer.left
        oh = outer.bottom - outer.top

        pt = POINT()
        if not user32.GetCursorPos(ctypes.byref(pt)):
            pt.x, pt.y = 0, 0
        hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            work = mi.rcWork
        else:
            work = RECT(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
        x = work.left + max(0, ((work.right - work.left) - ow) // 2)
        y = work.top + max(0, ((work.bottom - work.top) - oh) // 2)

        user32.ShowWindow(hwnd, SW_SHOWNORMAL)
        user32.SetWindowPos(hwnd, None, x, y, ow, oh, SWP_SHOWWINDOW)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        user32.InvalidateRect(hwnd, None, True)
        user32.UpdateWindow(hwnd)
        combo = self._settings_combo.get("L")
        if combo:
            user32.SetFocus(combo)
        self.log(f"Settings window shown at ({x},{y}) {ow}x{oh}")

    def _hide_settings(self) -> None:
        if self._settings_hwnd:
            user32.ShowWindow(self._settings_hwnd, SW_HIDE)

    # ------------------------------------------------------ 设置窗口绘制
    def _fill_round_rect(self, hdc, rect: RECT, radius: int, fill: int, border: int | None) -> None:
        brush = gdi32.CreateSolidBrush(fill)
        if border is not None:
            pen = gdi32.CreatePen(PS_SOLID, 1, border)
        else:
            pen = gdi32.GetStockObject(NULL_PEN)
        old_brush = gdi32.SelectObject(hdc, brush)
        old_pen = gdi32.SelectObject(hdc, pen)
        gdi32.RoundRect(hdc, rect.left, rect.top, rect.right, rect.bottom, radius * 2, radius * 2)
        gdi32.SelectObject(hdc, old_pen)
        gdi32.SelectObject(hdc, old_brush)
        gdi32.DeleteObject(brush)
        if border is not None:
            gdi32.DeleteObject(pen)

    def _draw_label(self, hdc, text: str, rect: RECT, font, color: int, flags: int) -> None:
        rc = RECT(rect.left, rect.top, rect.right, rect.bottom)
        old_font = gdi32.SelectObject(hdc, font)
        gdi32.SetBkMode(hdc, TRANSPARENT)
        gdi32.SetTextColor(hdc, color)
        user32.DrawTextW(hdc, text, -1, ctypes.byref(rc), flags)
        gdi32.SelectObject(hdc, old_font)

    def _paint_settings(self, hwnd) -> None:
        ps = PAINTSTRUCT()
        hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
        if not hdc:
            return
        try:
            fonts = self._settings_fonts
            client = RECT(0, 0, SETTINGS_W, SETTINGS_H)
            user32.FillRect(hdc, ctypes.byref(client), self._white_brush or gdi32.GetStockObject(0))

            # 顶部图标与标题
            if self._icon_app:
                user32.DrawIconEx(hdc, 28, 20, self._icon_app, 44, 44, 0, None, DI_NORMAL)
            self._draw_label(
                hdc, "Mouse-To-Key Mapping",
                RECT(84, 14, 470, 58), fonts["title"], COLOR_TEXT,
                DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )
            self._draw_label(
                hdc, "自定义鼠标按键映射工具 · 后台轻量运行",
                RECT(84, 54, 460, 82), fonts["subtitle"], COLOR_MUTED,
                DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )

            # 右上角状态胶囊（ON 绿色 / OFF 灰蓝）
            on = self.mapping_on
            pill_rect = RECT(480, 26, 632, 66)
            self._fill_round_rect(hdc, pill_rect, 20, COLOR_ACCENT if on else COLOR_GRAY_PILL, None)
            self._draw_label(
                hdc, "当前状态：ON" if on else "当前状态：OFF",
                RECT(480, 26, 632, 66), fonts["pill"], COLOR_WHITE,
                DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )

            # 分隔线
            line_rect = RECT(28, 92, 632, 93)
            line_brush = gdi32.CreateSolidBrush(COLOR_BORDER)
            user32.FillRect(hdc, ctypes.byref(line_rect), line_brush)
            gdi32.DeleteObject(line_brush)

            # 表头背景提示（留白即可，文字由 STATIC 绘制）
            # 四行卡片背景
            for i in range(len(BUTTON_ORDER)):
                y = SETTINGS_ROW_Y0 + i * (SETTINGS_ROW_H + SETTINGS_ROW_GAP)
                self._fill_round_rect(
                    hdc, RECT(28, y, 632, y + SETTINGS_ROW_H), 12,
                    COLOR_CARD, COLOR_BORDER,
                )

            # 底部状态行
            status_color = {
                "ok": COLOR_ACCENT_TEXT,
                "dirty": COLOR_AMBER,
                "error": COLOR_RED,
                "info": COLOR_MUTED,
            }.get(self._settings_status_kind, COLOR_MUTED)
            self._draw_label(
                hdc, f"● {self._settings_status_text}",
                RECT(28, 410, 632, 438), fonts["status"], status_color,
                DT_LEFT | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )

            # 底部说明
            self._draw_label(
                hdc, "F1：全局开启 / 关闭映射  ·  关闭本窗口后程序继续在托盘后台运行",
                RECT(28, 500, 632, 524), fonts["hint"], COLOR_HINT,
                DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )
        finally:
            user32.EndPaint(hwnd, ctypes.byref(ps))

    def _draw_owner_button(self, lparam) -> bool:
        try:
            dis = ctypes.cast(lparam, ctypes.POINTER(DRAWITEMSTRUCT)).contents
            cid = int(dis.CtlID)
            hdc = dis.hDC
            w = max(1, int(dis.rcItem.right - dis.rcItem.left))
            h = max(1, int(dis.rcItem.bottom - dis.rcItem.top))
            pressed = bool(dis.itemState & ODS_SELECTED)
            disabled = bool(dis.itemState & ODS_DISABLED)
            focused = bool(dis.itemState & ODS_FOCUS)
            rc = RECT(0, 0, w, h)

            if cid == IDC_BTN_SAVE:
                fill = COLOR_ACCENT_DARK if pressed else COLOR_ACCENT
                border = fill
                text_color = COLOR_WHITE
                text = "保存配置"
            elif cid == IDC_BTN_DEFAULT:
                fill = COLOR_BTN_PRESSED if pressed else COLOR_WHITE
                border = COLOR_BTN_BORDER
                text_color = COLOR_MUTED if disabled else COLOR_TEXT
                text = "恢复默认配置"
            elif cid == IDC_BTN_EXIT:
                fill = COLOR_EXIT_PRESSED if pressed else COLOR_WHITE
                border = RGB(252, 165, 165) if pressed else COLOR_BTN_BORDER
                text_color = RGB(185, 28, 28) if pressed else COLOR_EXIT_TEXT
                text = "退出程序"
            else:
                return False

            self._fill_round_rect(hdc, rc, 12, fill, border)
            if focused and not pressed:
                inner = RECT(2, 2, w - 2, h - 2)
                self._fill_round_rect(hdc, inner, 10, fill, COLOR_ACCENT if cid == IDC_BTN_SAVE else COLOR_BTN_BORDER)

            self._draw_label(
                hdc, text, RECT(0, 0, w, h), self._settings_fonts["button"], text_color,
                DT_CENTER | DT_VCENTER | DT_SINGLELINE | DT_NOPREFIX,
            )
            return True
        except Exception as exc:
            self.log(f"draw owner button exception: {exc!r}")
            return False

    def _settings_wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_PAINT:
                self._paint_settings(hwnd)
                return 0
            if msg == WM_ERASEBKGND:
                return 1
            if msg == WM_CTLCOLORSTATIC:
                hdc = wparam
                ctrl_hwnd = lparam
                ctrl_id = int(user32.GetDlgCtrlID(ctrl_hwnd))
                if ctrl_id in self._settings_card_ids:
                    gdi32.SetBkColor(hdc, COLOR_CARD)
                    gdi32.SetTextColor(
                        hdc,
                        COLOR_ACCENT_TEXT if ctrl_id in IDC_BIND_IDS.values() else COLOR_TEXT,
                    )
                    return int(self._card_brush or 0)
                gdi32.SetBkColor(hdc, COLOR_WHITE)
                gdi32.SetTextColor(hdc, COLOR_TEXT)
                return int(self._white_brush or 0)
            if msg == WM_DRAWITEM:
                if self._draw_owner_button(lparam):
                    return 1
                return 0
            if msg == WM_COMMAND:
                ctrl_id = int(wparam) & 0xFFFF
                code = (int(wparam) >> 16) & 0xFFFF
                if code == CBN_SELCHANGE and ctrl_id in IDC_COMBO_IDS.values():
                    self._on_combo_changed()
                    return 0
                if code == BN_CLICKED:
                    if ctrl_id == IDC_BTN_SAVE:
                        self._on_save_clicked()
                        return 0
                    if ctrl_id == IDC_BTN_DEFAULT:
                        self._on_restore_defaults_clicked()
                        return 0
                    if ctrl_id == IDC_BTN_EXIT:
                        self._on_exit_clicked()
                        return 0
                return 0
            if msg == WM_CLOSE:
                # 关闭设置窗口只隐藏到托盘，后台监听保持运行
                self._hide_settings()
                self.log("Settings window hidden (app keeps running in tray)")
                return 0
            if msg == WM_DESTROY:
                return 0
        except Exception as exc:
            self.log(f"settings wndproc exception: {exc!r}")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ------------------------------------------------------------------ 托盘
    def _make_nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = TRAY_ICON_ID
        nid.uFlags = flags
        return nid

    def _tooltip(self, on: bool | None = None) -> str:
        if on is None:
            on = self.mapping_on
        if on:
            return "Mouse-To-Key Mapping · ON｜映射已开启（按 F1 关闭）"
        return "Mouse-To-Key Mapping · OFF｜映射已关闭（按 F1 开启）"

    def _tray_add(self, force: bool = False) -> bool:
        if not self.hwnd:
            return False
        nid = self._make_nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        nid.uCallbackMessage = WM_APP_TRAY
        nid.hIcon = self._icon_on if self.mapping_on else self._icon_off
        nid.szTip = self._tooltip()
        if force:
            old = self._make_nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(old))
        ctypes.set_last_error(0)
        ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
        if not ok:
            err1 = _short_error()
            # 可能上次残留，先删除再添加一次
            old = self._make_nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(old))
            ctypes.set_last_error(0)
            ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
            if not ok:
                self.log(f"Shell_NotifyIconW(ADD) failed: {err1} / {_short_error()}")
        self._tray_added = ok
        return ok

    def _tray_update(self, balloon_title: str | None = None, balloon_info: str | None = None) -> None:
        if not self.hwnd:
            return
        if not self._tray_added:
            self._tray_add()
        flags = NIF_ICON | NIF_TIP
        if balloon_info:
            flags |= NIF_INFO
        nid = self._make_nid(flags)
        nid.hIcon = self._icon_on if self.mapping_on else self._icon_off
        nid.szTip = self._tooltip()
        if balloon_info:
            nid.szInfoTitle = balloon_title or APP_TITLE
            nid.szInfo = balloon_info
            nid.dwInfoFlags = NIIF_INFO | NIIF_NOSOUND
            nid.uVersion = 4000
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _show_balloon(self, title: str, info: str) -> None:
        if not self.hwnd:
            return
        if not self._tray_added:
            self._tray_add()
        nid = self._make_nid(NIF_INFO)
        nid.szInfoTitle = title[:63]
        nid.szInfo = info[:255]
        nid.dwInfoFlags = NIIF_INFO | NIIF_NOSOUND
        nid.uVersion = 4000
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _tray_remove(self) -> None:
        if self._tray_added and self.hwnd:
            nid = self._make_nid(0)
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        self._tray_added = False

    def _show_tray_menu(self) -> None:
        if not self.hwnd or self._exiting:
            return
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            on = self.mapping_on
            state_text = "ON · 映射已开启" if on else "OFF · 映射已关闭"
            user32.AppendMenuW(hmenu, MF_STRING | MF_DISABLED | MF_GRAYED, 0, f"Mouse-To-Key Mapping  当前：{state_text}")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_SETTINGS, "打开设置界面...")
            toggle_text = "关闭映射  (F1)" if on else "开启映射  (F1)"
            user32.AppendMenuW(hmenu, MF_STRING, CMD_TOGGLE, toggle_text)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_STATUS, "显示当前状态")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_EXIT, "退出 Mouse-To-Key Mapping")

            pt = POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(self.hwnd)
            cmd = user32.TrackPopupMenu(
                hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x, pt.y, 0, self.hwnd, None,
            )
            user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        finally:
            user32.DestroyMenu(hmenu)

        if cmd == CMD_SETTINGS:
            self._show_settings(reset_values=True)
        elif cmd == CMD_TOGGLE:
            self._post_toggle("tray_menu")
        elif cmd == CMD_STATUS:
            self._show_status_feedback()
        elif cmd == CMD_EXIT:
            user32.PostMessageW(self.hwnd, WM_APP_EXIT, 0, 0)

    def _show_status_feedback(self) -> None:
        on = self.mapping_on
        self._show_hud(on)
        if on:
            self._show_balloon(
                "Mouse-To-Key Mapping · ON",
                f"映射已开启：{mapping_summary_zh(self.mapping)}。再按 F1 关闭。",
            )
        else:
            self._show_balloon(
                "Mouse-To-Key Mapping · OFF",
                "映射已关闭，鼠标已恢复原生功能。按 F1 可开启。",
            )

    # ------------------------------------------------------------------ HUD
    def _show_hud(self, on: bool, duration_ms: int | None = None) -> None:
        if not self.hud_hwnd:
            return
        self._hud_on = bool(on)
        duration = duration_ms or self._hud_duration_ms

        x, y = 0, 0
        pt = POINT()
        if user32.GetCursorPos(ctypes.byref(pt)):
            hmon = user32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                work = mi.rcWork
            else:
                work = RECT(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
        else:
            work = RECT(0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
        x = work.left + max(0, ((work.right - work.left) - HUD_W) // 2)
        y = work.top + 56

        user32.SetWindowPos(
            self.hud_hwnd, HWND_TOPMOST, x, y, HUD_W, HUD_H,
            SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        user32.InvalidateRect(self.hud_hwnd, None, True)
        user32.UpdateWindow(self.hud_hwnd)
        user32.SetTimer(self.hud_hwnd, HUD_TIMER_ID, duration, None)
        self._hud_timer_active = True

    def _hide_hud(self) -> None:
        if self.hud_hwnd:
            user32.KillTimer(self.hud_hwnd, HUD_TIMER_ID)
            user32.ShowWindow(self.hud_hwnd, SW_HIDE)
        self._hud_timer_active = False

    def _hud_wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == 0x000F:  # WM_PAINT
                ps = PAINTSTRUCT()
                hdc = user32.BeginPaint(hwnd, ctypes.byref(ps))
                if hdc:
                    rc = RECT(0, 0, HUD_W, HUD_H)
                    bg_color = RGB(22, 163, 74) if self._hud_on else RGB(71, 85, 105)
                    brush = gdi32.CreateSolidBrush(bg_color)
                    user32.FillRect(hdc, ctypes.byref(rc), brush)
                    gdi32.DeleteObject(brush)

                    gdi32.SetBkMode(hdc, TRANSPARENT)
                    gdi32.SetTextColor(hdc, RGB(255, 255, 255))
                    font = gdi32.CreateFontW(
                        -21, 0, 0, 0, FW_BOLD, 0, 0, 0, DEFAULT_CHARSET,
                        0, 0, CLEARTYPE_QUALITY, 0, "Microsoft YaHei UI",
                    )
                    old = gdi32.SelectObject(hdc, font)
                    text = (
                        "● ON　映射已开启 · 按 F1 关闭"
                        if self._hud_on
                        else "● OFF　映射已关闭 · 按 F1 开启"
                    )
                    user32.DrawTextW(hdc, text, -1, ctypes.byref(rc), DT_CENTER | DT_VCENTER | DT_SINGLELINE)
                    gdi32.SelectObject(hdc, old)
                    gdi32.DeleteObject(font)
                    user32.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            if msg == 0x0113:  # WM_TIMER
                if wparam == HUD_TIMER_ID:
                    user32.KillTimer(hwnd, HUD_TIMER_ID)
                    user32.ShowWindow(hwnd, SW_HIDE)
                    self._hud_timer_active = False
                return 0
            if msg == 0x0014:  # WM_ERASEBKGND
                return 1
        except Exception as exc:
            self.log(f"hud wndproc exception: {exc!r}")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ------------------------------------------------------------- 主窗口消息
    def _on_state_changed(self, on: bool) -> None:
        # 用托盘图标/提示 + 顶部悬浮 HUD 反馈状态。
        # 不使用系统气泡，避免快速连续切换时旧气泡残留造成状态误导。
        self._tray_update()
        self._show_hud(on)
        if self._settings_hwnd:
            user32.InvalidateRect(self._settings_hwnd, None, False)

    def _main_wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_APP_TRAY:
                ev = int(lparam) & 0xFFFF
                if ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_tray_menu()
                elif ev == WM_LBUTTONDBLCLK:
                    self._show_settings(reset_values=True)
                elif ev == WM_LBUTTONUP:
                    self._show_status_feedback()
                return 0
            if msg == WM_APP_STATE:
                self._on_state_changed(bool(wparam))
                return 0
            if msg == WM_APP_SHOW_SETTINGS:
                self._show_settings(reset_values=True)
                return 0
            if msg == WM_APP_EXIT:
                self._shutdown_ui()
                return 0
            if msg == self._msg_taskbar_created and self._msg_taskbar_created:
                self.log("TaskbarCreated received, re-adding tray icon")
                self._tray_add(force=True)
                return 0
            if msg == WM_CLOSE:
                self._shutdown_ui()
                return 0
            if msg == WM_QUERYENDSESSION:
                # 注销/关机前先释放按键
                self._post_quit_hook()
                return 1
            if msg == WM_ENDSESSION:
                self._shutdown_ui()
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception as exc:
            self.log(f"main wndproc exception: {exc!r}")
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _post_quit_hook(self) -> None:
        tid = self._hook_tid
        if tid and self._hook_thread and self._hook_thread.is_alive():
            user32.PostThreadMessageW(tid, WM_APP_QUIT, 0, 0)

    def _shutdown_ui(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self._exiting = True
        self.log("Shutting down UI")

        try:
            self._post_quit_hook()
            thread = self._hook_thread
            if thread and thread.is_alive():
                thread.join(timeout=2.5)
            if thread and thread.is_alive():
                self.log("Hook thread join timeout; forcing key release")
                self._emergency_release()
        except Exception as exc:
            self.log(f"shutdown hook cleanup error: {exc!r}")
            self._emergency_release()

        try:
            self._tray_remove()
        except Exception as exc:
            self.log(f"tray remove error: {exc!r}")
        try:
            if self.hud_hwnd:
                hud = self.hud_hwnd
                self.hud_hwnd = None
                user32.DestroyWindow(hud)
        except Exception as exc:
            self.log(f"hud destroy error: {exc!r}")
        try:
            if self._settings_hwnd:
                settings = self._settings_hwnd
                self._settings_hwnd = None
                user32.DestroyWindow(settings)
        except Exception as exc:
            self.log(f"settings destroy error: {exc!r}")
        try:
            hwnd = self.hwnd
            if hwnd:
                self.hwnd = None
                user32.DestroyWindow(hwnd)
        except Exception as exc:
            self.log(f"main window destroy error: {exc!r}")
        try:
            for font in self._settings_fonts.values():
                if font:
                    gdi32.DeleteObject(font)
            self._settings_fonts.clear()
            for brush in (self._white_brush, self._card_brush):
                if brush:
                    gdi32.DeleteObject(brush)
            self._white_brush = None
            self._card_brush = None
        except Exception as exc:
            self.log(f"gdi cleanup error: {exc!r}")
        self.log("Shutdown complete")

    # ---------------------------------------------------------------- 启动 / 退出
    def _acquire_single_instance(self) -> bool:
        ctypes.set_last_error(0)
        self._mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if not self._mutex:
            self.log(f"CreateMutexW failed: {_short_error()}")
            return True  # 不因互斥量失败而阻止运行
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(self._mutex)
            self._mutex = None
            return False
        self._mutex_acquired = True
        return True

    def _release_mutex(self) -> None:
        if self._mutex and self._mutex_acquired:
            kernel32.CloseHandle(self._mutex)
        self._mutex = None
        self._mutex_acquired = False

    def _start_hook_thread(self) -> bool:
        self._hook_ready.clear()
        self._hook_error = None
        self._hook_thread = threading.Thread(
            target=self._hook_thread_main, name="Hook", daemon=True
        )
        self._hook_thread.start()
        self._hook_ready.wait(5.0)
        if self._hook_error:
            return False
        if not self._hooks_active:
            self._hook_error = "钩子线程启动超时"
            return False
        return True

    def run(self) -> int:
        if not self._acquire_single_instance():
            # 已有实例：通知它把设置窗口带到前台，而不是弹出阻塞提示框
            existing = user32.FindWindowW(MAIN_CLASS_NAME, APP_TITLE)
            if existing:
                user32.PostMessageW(existing, WM_APP_SHOW_SETTINGS, 0, 0)
                self.log("Another instance is running; requested it to show settings")
            else:
                user32.MessageBoxW(
                    None,
                    "Mouse-To-Key Mapping 已在后台运行。\n\n"
                    "· 按 F1 开启 / 关闭鼠标映射\n"
                    "· 双击任务栏通知区域的 Mouse-To-Key Mapping 图标可打开设置界面",
                    "Mouse-To-Key Mapping",
                    MB_OK | MB_ICONINFORMATION | MB_TOPMOST | MB_SETFOREGROUND,
                )
            return 0

        atexit.register(self._emergency_release)
        self.log(f"=== {APP_NAME} v{APP_VERSION} starting (pid={os.getpid()}) ===")
        self.log(
            f"Config: status={self._config_status} path={self.config_path} "
            f"mapping=[{format_mapping(self.mapping)}]"
        )
        if self._config_message:
            self.log(f"Config notice: {self._config_message.replace(chr(10), ' | ')}")
        exit_code = 0
        try:
            self._load_icons()
            self._create_ui_brushes()
            self._register_window_classes()
            self._create_windows()
            self._tray_add(force=True)

            if not self._start_hook_thread():
                err = self._hook_error or "未知错误"
                self.log(f"Startup failed: {err}")
                user32.MessageBoxW(
                    None,
                    "Mouse-To-Key Mapping 启动失败：无法安装全局输入钩子。\n\n"
                    f"详细信息：{err}\n\n"
                    "请检查安全软件是否拦截了全局钩子，然后重试。",
                    "Mouse-To-Key Mapping",
                    MB_OK | MB_ICONERROR | MB_TOPMOST | MB_SETFOREGROUND,
                )
                exit_code = 1
                self._shutdown_ui()
                return exit_code

            # 配置文件损坏/不可读时给出明确提示（此时已恢复默认并尽量重写文件）
            if self._config_message:
                user32.MessageBoxW(
                    None,
                    self._config_message,
                    CONFIG_PROMPT_TITLE,
                    MB_OK | MB_ICONWARNING | MB_TOPMOST | MB_SETFOREGROUND,
                )

            # 启动后默认 OFF，并打开设置窗口；关闭窗口后继续在托盘后台运行
            self._show_settings(reset_values=True)

            msg = wintypes.MSG()
            while True:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except KeyboardInterrupt:
            self.log("KeyboardInterrupt received")
        except Exception as exc:
            self.log(f"Fatal error: {exc!r}")
            exit_code = 1
            user32.MessageBoxW(
                None,
                f"Mouse-To-Key Mapping 发生异常并将退出：\n{exc!r}",
                "Mouse-To-Key Mapping",
                MB_OK | MB_ICONERROR | MB_TOPMOST,
            )
        finally:
            self._shutdown_ui()
            self._release_mutex()
            self.log(f"=== {APP_NAME} exited (code={exit_code}) ===")
        return exit_code


# ---------------------------------------------------------------------------
# 自检（源码运行时：python momo_plugin.py --self-test）
# ---------------------------------------------------------------------------
def _run_self_test() -> int:
    """不安装系统钩子的纯逻辑自检：动态映射、引用计数、F1 消抖与安全热更新。"""
    app = MoMoPluginApp()
    app.mapping = default_mapping()
    sent: list[tuple[str, bool]] = []
    app.send_key_target = lambda t, d: (sent.append((t, d)) or True)  # type: ignore[assignment]

    # 1) OFF 时鼠标事件全部放行
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is False
    assert sent == []

    # 2) F1 开启（默认映射：L=Space, R=Z, X1=X, X2=C）
    app.toggle_mapping("test")
    assert app.mapping_on is True
    sent.clear()

    # 3) 四键 down/up 按动态目标键一对一发送
    events = [
        (WM_LBUTTONDOWN, 0), (WM_LBUTTONUP, 0),
        (WM_RBUTTONDOWN, 0), (WM_RBUTTONUP, 0),
        (WM_XBUTTONDOWN, XBUTTON1 << 16), (WM_XBUTTONUP, XBUTTON1 << 16),
        (WM_XBUTTONDOWN, XBUTTON2 << 16), (WM_XBUTTONUP, XBUTTON2 << 16),
    ]
    for msg, data in events:
        assert app.handle_mouse_message(msg, data) is True
    assert sent == [
        ("Space", True), ("Space", False), ("Z", True), ("Z", False),
        ("X", True), ("X", False), ("C", True), ("C", False),
    ], sent
    assert sent_targets(app) == []

    # 4) 重复 DOWN 不重复触发；关闭映射时自动释放
    sent.clear()
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
    assert sent == [("Space", True)]
    app.toggle_mapping("test")
    assert app.mapping_on is False
    assert sent == [("Space", True), ("Space", False)]
    assert app.keys_down == set()
    assert app.handle_mouse_message(WM_LBUTTONUP) is False

    # 5) 动态映射：四个鼠标键可以绑定到任意 A-Z / Space（示例绑定 A/A/A/A）
    app.mapping = {"L": "A", "R": "A", "X1": "A", "X2": "A"}
    app.toggle_mapping("test")
    sent.clear()
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
    assert sent == [("A", True)]
    # 其余同目标鼠标键按下只增加引用，不重复 KeyDown
    assert app.handle_mouse_message(WM_RBUTTONDOWN) is True
    assert app.handle_mouse_message(WM_XBUTTONDOWN, XBUTTON1 << 16) is True
    assert sent == [("A", True)]
    # 前两个释放后仍被 X1 占用 -> 不发送 KeyUp
    assert app.handle_mouse_message(WM_LBUTTONUP) is True
    assert app.handle_mouse_message(WM_RBUTTONUP) is True
    assert sent == [("A", True)]
    assert app._target_refs == {"A": 1}
    # 最后一个占用者释放 -> 恰好发送一次 KeyUp
    assert app.handle_mouse_message(WM_XBUTTONUP, XBUTTON1 << 16) is True
    assert sent == [("A", True), ("A", False)]
    assert app._target_refs == {}
    assert app.keys_down == set()
    # 再次独立按下 X2 正常
    assert app.handle_mouse_message(WM_XBUTTONDOWN, XBUTTON2 << 16) is True
    assert app.handle_mouse_message(WM_XBUTTONUP, XBUTTON2 << 16) is True
    assert sent == [("A", True), ("A", False), ("A", True), ("A", False)]

    # 5b) 交叉占用：L=A, R=B, X1=A -> 顺序 L down, R down, X1 down, L up, R up, X1 up
    app.mapping = {"L": "A", "R": "B", "X1": "A", "X2": "Space"}
    sent.clear()
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
    assert app.handle_mouse_message(WM_RBUTTONDOWN) is True
    assert app.handle_mouse_message(WM_XBUTTONDOWN, XBUTTON1 << 16) is True
    assert app.handle_mouse_message(WM_LBUTTONUP) is True
    assert app.handle_mouse_message(WM_RBUTTONUP) is True
    assert app.handle_mouse_message(WM_XBUTTONUP, XBUTTON1 << 16) is True
    assert sent == [("A", True), ("B", True), ("B", False), ("A", False)], sent

    # 6) 映射开启且按住按键时热更新配置：先释放旧键，再切换，不卡键
    app.mapping = default_mapping()
    sent.clear()
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
    assert sent == [("Space", True)]
    assert app.apply_mapping_safely({"L": "K", "R": "Q", "X1": "Space", "X2": "Y"}) is True
    assert sent == [("Space", True), ("Space", False)], sent
    assert app.button_down == {} and app._target_refs == {}
    # 物理左键还按着：此时抬起放行原生 Up，不重复注入
    assert app.handle_mouse_message(WM_LBUTTONUP) is False
    # 重新按下按新映射发送 K
    assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
    assert app.handle_mouse_message(WM_LBUTTONUP) is True
    assert sent[-2:] == [("K", True), ("K", False)]
    assert app.keys_down == set()
    # 所有 27 个目标均可作为动态目标发送
    assert len(TARGET_VK) == 27
    for idx, target in enumerate(TARGET_KEYS):
        app.mapping = {"L": target, "R": target, "X1": target, "X2": target}
        sent.clear()
        assert app.handle_mouse_message(WM_LBUTTONDOWN) is True
        assert app.handle_mouse_message(WM_LBUTTONUP) is True
        assert sent == [(target, True), (target, False)], (idx, target, sent)

    # 7) F1 消抖与长按重复
    app.mapping_on = False
    app.release_all_keys()
    app._f1_held = False
    app._f1_last_toggle = 0.0
    app._f1_last_event = 0.0
    app.toggle_mapping = lambda src: setattr(app, "mapping_on", not app.mapping_on)  # type: ignore
    app.handle_f1_event(True, now=100.0)
    assert app.mapping_on is True
    app.handle_f1_event(True, now=100.5)
    app.handle_f1_event(True, now=100.6)
    assert app.mapping_on is True
    app.handle_f1_event(False, now=100.8)
    app.handle_f1_event(True, now=101.0)
    assert app.mapping_on is False
    app.handle_f1_event(False, now=101.02)
    app.handle_f1_event(True, now=101.05)
    assert app.mapping_on is False

    print(f"[self-test] OK  targets={len(TARGET_VK)}  NOTIFYICONDATAW size={ctypes.sizeof(NOTIFYICONDATAW)}  INPUT size={ctypes.sizeof(INPUT)}")
    return 0


def sent_targets(app: MoMoPluginApp) -> list[str]:
    return list(app._target_refs.keys())


def main() -> int:
    if "--self-test" in sys.argv:
        return _run_self_test()
    return MoMoPluginApp().run()


if __name__ == "__main__":
    sys.exit(main())