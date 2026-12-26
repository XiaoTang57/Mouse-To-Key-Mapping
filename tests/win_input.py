# -*- coding: utf-8 -*-
"""测试辅助：通过 SendInput 注入鼠标/键盘事件（仅用于自动化验证）。"""
from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
XBUTTON1 = 0x0001
XBUTTON2 = 0x0002
KEYEVENTF_KEYUP = 0x0002


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _U)]


user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetWindowPos.restype = wintypes.BOOL

TEST_TAG = 0x54455354  # 'TEST'


def _send(inp: INPUT) -> bool:
    n = user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
    if n != 1:
        raise OSError(f"SendInput failed: {ctypes.get_last_error()}")
    return True


def mouse_down(button: str) -> None:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    if button == "L":
        inp.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, TEST_TAG)
    elif button == "R":
        inp.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_RIGHTDOWN, 0, TEST_TAG)
    elif button == "X1":
        inp.mi = MOUSEINPUT(0, 0, XBUTTON1, MOUSEEVENTF_XDOWN, 0, TEST_TAG)
    elif button == "X2":
        inp.mi = MOUSEINPUT(0, 0, XBUTTON2, MOUSEEVENTF_XDOWN, 0, TEST_TAG)
    else:
        raise ValueError(button)
    _send(inp)


def mouse_up(button: str) -> None:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    if button == "L":
        inp.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, TEST_TAG)
    elif button == "R":
        inp.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_RIGHTUP, 0, TEST_TAG)
    elif button == "X1":
        inp.mi = MOUSEINPUT(0, 0, XBUTTON1, MOUSEEVENTF_XUP, 0, TEST_TAG)
    elif button == "X2":
        inp.mi = MOUSEINPUT(0, 0, XBUTTON2, MOUSEEVENTF_XUP, 0, TEST_TAG)
    else:
        raise ValueError(button)
    _send(inp)


def click(button: str, hold: float = 0.07, gap: float = 0.14) -> None:
    mouse_down(button)
    time.sleep(hold)
    mouse_up(button)
    time.sleep(gap)


def key_down(vk: int, scan: int | None = None) -> None:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    if scan is None:
        scan = user32.MapVirtualKeyW(vk, 0)
    inp.ki = KEYBDINPUT(vk, scan, 0, 0, TEST_TAG)
    _send(inp)


def key_up(vk: int, scan: int | None = None) -> None:
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    if scan is None:
        scan = user32.MapVirtualKeyW(vk, 0)
    inp.ki = KEYBDINPUT(vk, scan, KEYEVENTF_KEYUP, 0, TEST_TAG)
    _send(inp)


def press_f1(hold: float = 0.08, gap: float = 0.25) -> None:
    key_down(0x70)
    time.sleep(hold)
    key_up(0x70)
    time.sleep(gap)