# -*- coding: utf-8 -*-
"""Mouse-To-Key Mapping 端到端测试：真实低级钩子 + SendInput + 探针窗口。

用法:
    python tests/test_e2e.py                 # 测试源码版（python src/momo_plugin.py）
    python tests/test_e2e.py --exe           # 测试打包后的 D:\\MoMo_Plugin\\Mouse-To-Key Mapping.exe
"""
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

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetForegroundWindow.restype = wintypes.HWND
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL

CREATE_NO_WINDOW = 0x08000000
APP_LOG = os.path.join(ROOT, "logs", "mouse_to_key_mapping.log")
PROBE_LOG = os.path.join(ROOT, "tests", "probe_events.log")
WM_APP_EXIT = 0x8000 + 3
WM_APP_TOGGLE = 0x8000 + 4


class CheckError(AssertionError):
    pass


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise CheckError(msg)
    print(f"  [PASS] {msg}")


def read_lines(path: str) -> list[str]:
    for _ in range(5):
        try:
            if not os.path.exists(path):
                return []
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return [ln.strip() for ln in f if ln.strip()]
        except OSError:
            time.sleep(0.05)
    return []


def wait_for(pred, timeout: float = 5.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = pred()
        if val:
            return val
        time.sleep(interval)
    return None


def filter_noise(lines: list[str]) -> list[str]:
    return [ln for ln in lines if ln not in ("CONTEXTMENU", "DESTROYED")]


def main() -> int:
    use_exe = "--exe" in sys.argv
    if use_exe:
        app_cmd = [os.path.join(ROOT, "Mouse-To-Key Mapping.exe")]
    else:
        app_cmd = [sys.executable, os.path.join(ROOT, "src", "momo_plugin.py")]
    if not os.path.exists(app_cmd[0]):
        print("app not found:", app_cmd[0])
        return 2

    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    os.makedirs(os.path.join(ROOT, "tests"), exist_ok=True)
    if os.path.exists(APP_LOG):
        os.remove(APP_LOG)
    if os.path.exists(PROBE_LOG):
        os.remove(PROBE_LOG)

    env = os.environ.copy()
    env["MOUSE_TO_KEY_MAPPING_ALLOW_INJECTED"] = "1"

    print(f"[setup] launching app: {app_cmd}")
    app_proc = subprocess.Popen(app_cmd, env=env, cwd=ROOT, creationflags=CREATE_NO_WINDOW)
    probe_proc = None
    try:
        hooks_line = wait_for(
            lambda: next((ln for ln in read_lines(APP_LOG) if "Hooks installed" in ln), None),
            timeout=8.0,
        )
        if not hooks_line:
            print("APP LOG:\n" + "\n".join(read_lines(APP_LOG)))
            raise CheckError("应用未能安装钩子 / 未出现 Hooks installed 日志")
        print("  app:", hooks_line)
        app_hwnd = int(re.search(r"hwnd=(\d+)", hooks_line).group(1))
        hook_tid = int(re.search(r"tid=(\d+)", hooks_line).group(1))
        check(app_proc.poll() is None, "程序启动后驻留后台运行")

        # 启动探针窗口
        probe_proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, "tests", "input_probe.py"), PROBE_LOG, "60"],
            cwd=ROOT, creationflags=CREATE_NO_WINDOW,
        )
        ready = wait_for(
            lambda: next((ln for ln in read_lines(PROBE_LOG) if ln.startswith("READY")), None),
            timeout=6.0,
        )
        check(ready is not None, f"探针窗口就绪: {ready}")
        probe_hwnd = int(re.search(r"hwnd=(\d+)", ready).group(1))
        wi.user32.SetCursorPos(400, 320)
        time.sleep(0.2)

        # 用一次真实（注入）左键点击让探针窗口获得焦点（此时映射为 OFF）
        wi.click("L")
        time.sleep(0.25)
        fg = wi.user32.GetForegroundWindow()
        if fg != probe_hwnd:
            # 再尝试一下置前
            wi.user32.SetForegroundWindow(probe_hwnd)
            time.sleep(0.2)
            fg = wi.user32.GetForegroundWindow()
        check(fg == probe_hwnd, "探针窗口已在前台并获得输入焦点")
        time.sleep(0.2)

        # ---------------------------------------------------------------
        print("\n[1] OFF 状态：鼠标四键应保持 Windows 原生行为")
        probe_pos = len(read_lines(PROBE_LOG))
        for b in ("L", "R", "X1", "X2"):
            wi.click(b)
        time.sleep(0.35)
        native = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        expected_native = [
            "LBUTTONDOWN", "LBUTTONUP", "RBUTTONDOWN", "RBUTTONUP",
            "XBUTTON1_DOWN", "XBUTTON1_UP", "XBUTTON2_DOWN", "XBUTTON2_UP",
        ]
        check(native == expected_native, f"OFF 时原生鼠标消息完整送达探针: {native}")

        # ---------------------------------------------------------------
        print("\n[2] 按 F1 开启映射（注入的 F1 不应传给目标窗口）")
        probe_pos = len(read_lines(PROBE_LOG))
        app_pos = len(read_lines(APP_LOG))
        wi.press_f1()
        time.sleep(0.45)
        new_probe = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        new_app = read_lines(APP_LOG)[app_pos:]
        check(any("Mapping -> ON" in ln for ln in new_app), "F1 切换后日志显示 Mapping -> ON")
        check(new_probe == [], f"F1 被全局拦截，探针未收到 F1: {new_probe}")
        check(wi.user32.GetForegroundWindow() == probe_hwnd, "切换 ON 后没有抢占目标窗口焦点")
        check(app_proc.poll() is None, "ON 状态下程序继续后台运行")

        # ---------------------------------------------------------------
        print("\n[3] ON 状态：四键映射为 Space / Z / X / C，且原生鼠标事件被拦截")
        probe_pos = len(read_lines(PROBE_LOG))
        for b in ("L", "R", "X1", "X2"):
            wi.click(b)
        time.sleep(0.4)
        mapped = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        expected_mapped = [
            "KEYDOWN vk=0x20", "KEYUP vk=0x20",   # 左键 -> Space
            "KEYDOWN vk=0x5A", "KEYUP vk=0x5A",   # 右键 -> Z
            "KEYDOWN vk=0x58", "KEYUP vk=0x58",   # 侧键1 -> X
            "KEYDOWN vk=0x43", "KEYUP vk=0x43",   # 侧键2 -> C
        ]
        check(mapped == expected_mapped, f"四键一对一映射且无原生鼠标事件: {mapped}")
        check(wi.user32.GetForegroundWindow() == probe_hwnd, "映射期间探针窗口保持前台焦点")

        # ---------------------------------------------------------------
        print("\n[4] 长按测试 + 按住期间按 F1 关闭：应立刻释放已注入按键")
        probe_pos = len(read_lines(PROBE_LOG))
        app_pos = len(read_lines(APP_LOG))
        wi.mouse_down("L")
        time.sleep(0.22)
        held = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        check(held == ["KEYDOWN vk=0x20"], f"按住左键只触发一次 Space KeyDown（无重复触发）: {held}")
        wi.press_f1(hold=0.07, gap=0.35)
        during_off = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        new_app = read_lines(APP_LOG)[app_pos:]
        check(any("Mapping -> OFF" in ln for ln in new_app), "再次按 F1 后日志显示 Mapping -> OFF")
        check(during_off == ["KEYDOWN vk=0x20", "KEYUP vk=0x20"],
              f"关闭映射时已按下的 Space 被立即释放（无粘键）: {during_off}")
        check(any("Released held keys" in ln for ln in new_app), "日志记录了释放已拦截按键")
        # 此时物理左键仍按着，抬起应原生放行
        probe_pos = len(read_lines(PROBE_LOG))
        wi.mouse_up("L")
        time.sleep(0.2)
        after_up = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        check("LBUTTONUP" in after_up, f"OFF 后鼠标恢复原生行为（收到抬起）: {after_up}")

        # ---------------------------------------------------------------
        print("\n[5] F1 防抖：极短时间连按两次只切换一次")
        app_pos = len(read_lines(APP_LOG))
        wi.key_down(0x70)
        time.sleep(0.04)
        wi.key_up(0x70)
        time.sleep(0.02)
        wi.key_down(0x70)  # 距上次切换 < 0.25s，应被防抖忽略
        time.sleep(0.04)
        wi.key_up(0x70)
        time.sleep(0.35)
        new_app = read_lines(APP_LOG)[app_pos:]
        toggles = [ln for ln in new_app if "Mapping ->" in ln]
        check(len(toggles) == 1 and "Mapping -> ON" in toggles[0],
              f"快速连按 F1 只切换一次，状态为 ON: {toggles}")
        # 等防抖窗口过后再按 F1 关闭
        time.sleep(0.3)
        app_pos = len(read_lines(APP_LOG))
        wi.press_f1()
        time.sleep(0.35)
        check(any("Mapping -> OFF" in ln for ln in read_lines(APP_LOG)[app_pos:]),
              "防抖窗口结束后 F1 可正常切换为 OFF")

        # ---------------------------------------------------------------
        print("\n[5b] 托盘菜单切换路径：向钩子线程投递 WM_APP_TOGGLE")
        app_pos = len(read_lines(APP_LOG))
        user32.PostThreadMessageW(wintypes.DWORD(hook_tid), WM_APP_TOGGLE, 0, 0)
        time.sleep(0.4)
        new_app = read_lines(APP_LOG)[app_pos:]
        check(any("Mapping -> ON (source=tray)" in ln for ln in new_app),
              f"托盘菜单命令可将映射切换为 ON: {new_app}")
        app_pos = len(read_lines(APP_LOG))
        user32.PostThreadMessageW(wintypes.DWORD(hook_tid), WM_APP_TOGGLE, 0, 0)
        time.sleep(0.4)
        new_app = read_lines(APP_LOG)[app_pos:]
        check(any("Mapping -> OFF (source=tray)" in ln for ln in new_app),
              f"托盘菜单命令可将映射切换为 OFF: {new_app}")

        # ---------------------------------------------------------------
        print("\n[6] 按住映射键时退出程序：应自动释放按键、卸载钩子且不残留进程")
        wi.press_f1()  # ON
        time.sleep(0.3)
        probe_pos = len(read_lines(PROBE_LOG))
        app_pos = len(read_lines(APP_LOG))
        wi.mouse_down("L")
        time.sleep(0.2)
        pre_exit = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        check(pre_exit == ["KEYDOWN vk=0x20"], f"退出前 Space 处于按下状态: {pre_exit}")
        # 模拟托盘“退出”菜单：向隐藏主窗口投递 WM_APP_EXIT
        user32.PostMessageW(wintypes.HWND(app_hwnd), WM_APP_EXIT, 0, 0)
        exited = wait_for(lambda: app_proc.poll() is not None, timeout=5.0)
        check(bool(exited), "收到退出请求后进程在 5 秒内完全退出")
        new_app = read_lines(APP_LOG)[app_pos:]
        post_exit = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        check(post_exit == ["KEYDOWN vk=0x20", "KEYUP vk=0x20"],
              f"退出时自动发送 KeyUp，未留下卡住的按键: {post_exit}")
        check(any("Hook thread stopped" in ln for ln in new_app), "钩子线程已停止并卸载钩子")
        check(any("Shutdown complete" in ln for ln in new_app), "托盘/窗口清理完成")
        wi.mouse_up("L")
        time.sleep(0.2)

        # 程序退出后 F1 不应再被拦截（钩子确实卸载）
        probe_pos = len(read_lines(PROBE_LOG))
        wi.press_f1()
        time.sleep(0.2)
        after_exit_f1 = filter_noise(read_lines(PROBE_LOG)[probe_pos:])
        check(after_exit_f1 == ["KEYDOWN vk=0x70", "KEYUP vk=0x70"],
              f"程序退出后 F1 恢复原生（钩子已彻底移除）: {after_exit_f1}")

        print("\n========== E2E ALL PASSED ==========")
        return 0
    except CheckError as exc:
        print(f"\n[FAIL] {exc}")
        print("\n--- APP LOG ---\n" + "\n".join(read_lines(APP_LOG)))
        print("\n--- PROBE LOG ---\n" + "\n".join(read_lines(PROBE_LOG)))
        return 1
    finally:
        if probe_proc and probe_proc.poll() is None:
            probe_proc.terminate()
        if app_proc.poll() is None:
            app_proc.terminate()
            try:
                app_proc.wait(timeout=2)
            except Exception:
                pass


if __name__ == "__main__":
    sys.exit(main())