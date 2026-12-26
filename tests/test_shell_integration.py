# -*- coding: utf-8 -*-
"""壳层集成测试：快捷方式启动、单实例、托盘左键 HUD、托盘右键菜单、退出清理。"""
from __future__ import annotations

import ctypes
import os
import re
import subprocess
import sys
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import win_input as wi  # noqa: E402

APP_LOG = os.path.join(ROOT, "logs", "mouse_to_key_mapping.log")
EXE = os.path.join(ROOT, "Mouse-To-Key Mapping.exe")
DESKTOP = os.path.expanduser(r"~\Desktop")
SHORTCUT = os.path.join(DESKTOP, "Mouse-To-Key Mapping.lnk")
WM_APP_TRAY = 0x8000 + 1
WM_APP_EXIT = 0x8000 + 3
WM_LBUTTONUP = 0x0202
WM_RBUTTONUP = 0x0205
CREATE_NO_WINDOW = 0x08000000

user32 = ctypes.WinDLL("user32", use_last_error=True)
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
user32.EnumWindows.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL


class CheckError(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise CheckError(msg)
    print("  [PASS]", msg)


def read_lines(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []


def wait_for(pred, timeout=6.0, interval=0.05):
    end = time.time() + timeout
    while time.time() < end:
        v = pred()
        if v:
            return v
        time.sleep(interval)
    return None


def visible_windows():
    res = []

    def cb(hwnd, lparam):
        try:
            if user32.IsWindowVisible(hwnd):
                cn = ctypes.create_unicode_buffer(256)
                user32.GetClassNameW(hwnd, cn, 256)
                n = user32.GetWindowTextLengthW(hwnd)
                tt = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, tt, n + 1)
                res.append((int(hwnd), cn.value, tt.value))
        except Exception:
            pass
        return True

    ref = WNDENUMPROC(cb)
    user32.EnumWindows(ref, 0)
    return res


def tasklist_momo() -> list[str]:
    try:
        r = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq Mouse-To-Key Mapping.exe", "/FO", "CSV", "/NH"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=10,
        )
        text = r.stdout.decode("mbcs", errors="ignore")
        return [ln for ln in text.splitlines() if "Mouse-To-Key Mapping.exe" in ln]
    except Exception:
        return []


def main() -> int:
    try:
        check(os.path.exists(SHORTCUT), f"桌面快捷方式存在: {SHORTCUT}")
        # 通过 WScript.Shell 读取快捷方式属性
        ps = (
            "$ws=New-Object -ComObject WScript.Shell;"
            f"$s=$ws.CreateShortcut('{SHORTCUT}');"
            "Write-Output ($s.TargetPath + '|' + $s.WorkingDirectory + '|' + $s.IconLocation)"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=15)
        props = r.stdout.strip().split("|")
        check(len(props) == 3 and os.path.normcase(props[0]) == os.path.normcase(EXE),
              f"快捷方式指向 {EXE}: {r.stdout.strip()}")

        check(tasklist_momo() == [], "测试开始前没有残留 Mouse-To-Key Mapping.exe 进程")
        if os.path.exists(APP_LOG):
            os.remove(APP_LOG)

        print("\n[1] 通过桌面快捷方式启动（Shell 关联）")
        os.startfile(SHORTCUT)
        hooks = wait_for(lambda: next((ln for ln in read_lines(APP_LOG) if "Hooks installed" in ln), None), timeout=10.0)
        check(bool(hooks), f"快捷方式双击后程序启动并安装钩子: {hooks}")
        hwnd = int(re.search(r"hwnd=(\d+)", hooks).group(1))
        check(1 <= len(tasklist_momo()) <= 2,
              f"快捷方式启动后仅运行一个实例（PyInstaller onefile 引导进程+主进程，共 {len(tasklist_momo())} 个同名进程）")
        settings = wait_for(lambda: user32.FindWindowW("MoMoPluginSettingsWindow", None) or None, timeout=6.0)
        check(bool(settings) and bool(user32.IsWindowVisible(settings)),
              "2.0 启动后直接显示中文设置界面（Mouse-To-Key Mapping 设置）")
        settings = int(settings)
        check(os.path.exists(os.path.join(ROOT, "config.json")), "启动时自动准备 config.json")

        print("\n[2] 关闭设置窗口后再次启动：单实例唤起已有设置界面，不产生第二个常驻进程")
        user32.PostMessageW(wintypes.HWND(settings), 0x0010, 0, 0)  # WM_CLOSE -> 隐藏到托盘
        hidden = wait_for(lambda: not user32.IsWindowVisible(wintypes.HWND(settings)), timeout=4.0)
        check(bool(hidden), "关闭设置窗口仅隐藏到系统托盘，后台继续监听")
        second = subprocess.Popen([EXE], cwd=ROOT)
        reshown = wait_for(lambda: bool(user32.IsWindowVisible(wintypes.HWND(settings))), timeout=6.0)
        check(bool(reshown), "再次启动唤起已运行实例的设置界面")
        rc = wait_for(lambda: second.poll() is not None, timeout=5.0)
        check(bool(rc), "第二个实例随即退出，不驻留后台")
        check(1 <= len(tasklist_momo()) <= 2, "第一个实例仍在后台运行")

        print("\n[3] 托盘左键：显示当前状态 HUD（后台驻留、F1 状态反馈）")
        hud = user32.FindWindowW("MoMoPluginHudWindow", None)
        check(bool(hud), "找到 HUD 悬浮提示窗口")
        check(not user32.IsWindowVisible(hud), "启动时 HUD 不显示（状态在设置界面与托盘中展示）")
        user32.PostMessageW(wintypes.HWND(hwnd), WM_APP_TRAY, 1, WM_LBUTTONUP)
        time.sleep(0.3)
        check(bool(user32.IsWindowVisible(hud)), "托盘左键点击后 HUD 立即显示当前状态")
        time.sleep(2.0)
        check(not user32.IsWindowVisible(hud), "状态 HUD 约 1.5 秒后自动隐藏，不打扰操作")

        print("\n[4] 托盘右键：弹出上下文菜单")
        user32.PostMessageW(wintypes.HWND(hwnd), WM_APP_TRAY, 1, WM_RBUTTONUP)
        menu = wait_for(
            lambda: next(((h, c, t) for h, c, t in visible_windows() if c == "#32768"), None),
            timeout=3.0,
        )
        check(menu is not None, "托盘右键弹出原生菜单（#32768）")
        # 用 Esc 关闭菜单
        wi.key_down(0x1B)
        time.sleep(0.05)
        wi.key_up(0x1B)
        gone = wait_for(lambda: not any(c == "#32768" for _, c, _ in visible_windows()), timeout=3.0)
        if not gone and menu:
            user32.PostMessageW(wintypes.HWND(menu[0]), 0x001F, 0, 0)  # WM_CANCELMODE
            gone = wait_for(lambda: not any(c == "#32768" for _, c, _ in visible_windows()), timeout=2.0)
        check(bool(gone), "菜单可正常关闭")

        print("\n[5] 退出：进程彻底退出，无残留")
        user32.PostMessageW(wintypes.HWND(hwnd), WM_APP_EXIT, 0, 0)
        gone_proc = wait_for(lambda: tasklist_momo() == [], timeout=6.0)
        check(bool(gone_proc), "退出后 tasklist 中不再有 Mouse-To-Key Mapping.exe 残留进程")
        logs = read_lines(APP_LOG)
        check(any("Hook thread stopped" in ln for ln in logs), "钩子线程已停止")
        check(any("Shutdown complete" in ln for ln in logs), "托盘与窗口已清理")

        print("\n========== SHELL INTEGRATION ALL PASSED ==========")
        return 0
    except CheckError as exc:
        print("\n[FAIL]", exc)
        print("--- APP LOG ---\n" + "\n".join(read_lines(APP_LOG)))
        return 1
    finally:
        # 兜底清理测试进程
        for ln in tasklist_momo():
            try:
                pid = ln.split('","')[1].strip('"')
                subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True, creationflags=CREATE_NO_WINDOW)
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())