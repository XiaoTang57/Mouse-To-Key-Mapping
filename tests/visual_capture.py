# -*- coding: utf-8 -*-
"""视觉检查辅助：启动程序，注入 F1 切换，截取 HUD / 通知 / 托盘区域截图。"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time

from PIL import ImageGrab

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import win_input as wi  # noqa: E402

APP_LOG = os.path.join(ROOT, "logs", "mouse_to_key_mapping.log")
EXE = os.path.join(ROOT, "Mouse-To-Key Mapping.exe")


def read_lines(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []


def wait_for(pred, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(0.05)
    return None


def main() -> int:
    if os.path.exists(APP_LOG):
        os.remove(APP_LOG)
    env = os.environ.copy()
    env["MOUSE_TO_KEY_MAPPING_ALLOW_INJECTED"] = "1"
    proc = subprocess.Popen([EXE], env=env, cwd=ROOT)
    try:
        hooks = wait_for(lambda: next((ln for ln in read_lines(APP_LOG) if "Hooks installed" in ln), None))
        if not hooks:
            print("no hooks")
            return 1
        hwnd = int(re.search(r"hwnd=(\d+)", hooks).group(1))
        time.sleep(0.6)
        # 启动时的 OFF HUD
        ImageGrab.grab().save(os.path.join(ROOT, "tests", "shot_startup_off.png"))
        time.sleep(2.2)  # 等启动 HUD 消失

        wi.press_f1()
        time.sleep(0.35)
        ImageGrab.grab().save(os.path.join(ROOT, "tests", "shot_on.png"))
        time.sleep(1.9)

        wi.press_f1()
        time.sleep(0.35)
        ImageGrab.grab().save(os.path.join(ROOT, "tests", "shot_off.png"))
        time.sleep(0.3)

        user32 = ctypes.WinDLL("user32")
        user32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        user32.PostMessageW(ctypes.c_void_p(hwnd), 0x8000 + 3, 0, 0)
        wait_for(lambda: proc.poll() is not None, timeout=4.0)
        print("captured: shot_startup_off.png, shot_on.png, shot_off.png; exited=", proc.poll())
        return 0
    finally:
        if proc.poll() is None:
            proc.terminate()


if __name__ == "__main__":
    sys.exit(main())