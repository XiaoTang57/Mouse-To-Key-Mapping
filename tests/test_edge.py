# -*- coding: utf-8 -*-
"""Microsoft Edge 实际兼容性测试（独立 Edge 配置 + 本地测试页 + 真实输入注入）。

流程:
  启动 Mouse-To-Key Mapping.exe -> 启动独立 Edge 实例打开本地测试页 -> OFF 原生点击
  -> F1 开启 -> 鼠标四键在 Edge 中应产生 Space/Z/X/C 且无原生点击/右键菜单
  -> F1 关闭 -> 原生点击/右键菜单恢复 -> 退出后钩子释放

用法: python tests/test_edge.py
"""
from __future__ import annotations

import ctypes
import http.server
import json
import os
import re
import shutil
import socketserver
import subprocess
import sys
import threading
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import win_input as wi  # noqa: E402

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
APP_LOG = os.path.join(ROOT, "logs", "mouse_to_key_mapping.log")
PAGE_FILE = os.path.join(ROOT, "tests", "edge_test_page.html")
PROFILE_DIR = os.path.join(ROOT, "tests", "_edge_profile")
REPORT_FILE = os.path.join(ROOT, "tests", "edge_test_report.txt")
WM_APP_EXIT = 0x8000 + 3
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
user32.GetForegroundWindow.restype = wintypes.HWND
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
HWND_TOPMOST = wintypes.HWND(-1)
SWP_SHOWWINDOW = 0x0040
SW_RESTORE = 9

PAGE_HTML = open(PAGE_FILE, "r", encoding="utf-8").read()


class TestServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr):
        super().__init__(addr, Handler)
        self.events: list[dict] = []
        self.lock = threading.Lock()

    def clear(self):
        with self.lock:
            self.events.clear()

    def snapshot(self) -> list[dict]:
        with self.lock:
            return sorted(list(self.events), key=lambda e: e.get("seq", 0))


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def do_GET(self):
        if self.path.split("?")[0] == "/page":
            data = PAGE_HTML.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_POST(self):
        if self.path == "/event":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(n)
                ev = json.loads(raw.decode("utf-8"))
                with self.server.lock:
                    self.server.events.append(ev)
            except Exception:
                pass
            self.send_response(204)
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()


class CheckError(AssertionError):
    pass


report_lines: list[str] = []


def out(line: str = "") -> None:
    print(line)
    report_lines.append(line)


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise CheckError(msg)
    out(f"  [PASS] {msg}")


def read_lines(path: str) -> list[str]:
    try:
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return [ln.strip() for ln in f if ln.strip()]
    except OSError:
        return []


def wait_for(pred, timeout: float = 5.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        val = pred()
        if val:
            return val
        time.sleep(interval)
    return None


def enum_visible_windows() -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []

    def cb(hwnd, lparam):
        try:
            if user32.IsWindowVisible(hwnd):
                n = user32.GetWindowTextLengthW(hwnd)
                if n > 0:
                    buf = ctypes.create_unicode_buffer(n + 1)
                    user32.GetWindowTextW(hwnd, buf, n + 1)
                    if buf.value:
                        found.append((int(hwnd), buf.value))
        except Exception:
            pass
        return True

    ref = WNDENUMPROC(cb)
    user32.EnumWindows(ref, 0)
    return found


def find_window(title_substr: str) -> int | None:
    for hwnd, title in enum_visible_windows():
        if title_substr in title:
            return hwnd
    return None


def focus_window(hwnd: int) -> None:
    user32.ShowWindow(hwnd, SW_RESTORE)
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 100, 100, 1000, 720, SWP_SHOWWINDOW)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    time.sleep(0.35)


def main() -> int:
    edge = next((p for p in EDGE_CANDIDATES if os.path.exists(p)), None)
    if not edge:
        out("Microsoft Edge not found; skip Edge test")
        return 2
    exe = os.path.join(ROOT, "Mouse-To-Key Mapping.exe")
    if not os.path.exists(exe):
        out("Mouse-To-Key Mapping.exe not found; build first")
        return 2

    if os.path.exists(APP_LOG):
        os.remove(APP_LOG)
    if os.path.exists(PROFILE_DIR):
        shutil.rmtree(PROFILE_DIR, ignore_errors=True)

    server = TestServer(("127.0.0.1", 0))
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    url = f"http://127.0.0.1:{port}/page"

    env = os.environ.copy()
    env["MOUSE_TO_KEY_MAPPING_ALLOW_INJECTED"] = "1"

    app_proc = None
    edge_proc = None
    edge_pid = None
    try:
        out(f"[setup] Edge = {edge}")
        out(f"[setup] page = {url}")
        app_proc = subprocess.Popen([exe], env=env, cwd=ROOT, creationflags=CREATE_NO_WINDOW)
        hooks_line = wait_for(
            lambda: next((ln for ln in read_lines(APP_LOG) if "Hooks installed" in ln), None),
            timeout=8.0,
        )
        if not hooks_line:
            raise CheckError("Mouse-To-Key Mapping 未安装钩子: " + "\n".join(read_lines(APP_LOG)))
        out("  app: " + hooks_line)
        app_hwnd = int(re.search(r"hwnd=(\d+)", hooks_line).group(1))

        edge_args = [
            edge,
            f"--user-data-dir={PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-extensions",
            "--disable-sync",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-features=msEdgeFirstRunExperience,msEdgeFRE,msEdgeSidebarV2",
            "--window-position=100,100",
            "--window-size=1000,720",
            "--app=" + url,
        ]
        out("[setup] launching Edge (separate profile) ...")
        edge_proc = subprocess.Popen(edge_args, cwd=ROOT)
        edge_pid = edge_proc.pid

        loaded = wait_for(
            lambda: any(e.get("type") == "load" for e in server.snapshot()),
            timeout=25.0, interval=0.2,
        )
        check(bool(loaded), "Edge 已打开本地测试页并完成加载")
        hwnd = wait_for(lambda: find_window("Mouse-To-Key Mapping Edge Test"), timeout=10.0, interval=0.2)
        if not hwnd:
            titles = [t for _, t in enum_visible_windows() if "Edge" in t or "Mouse-To-Key" in t]
            raise CheckError(f"未找到 Edge 测试窗口；当前含 Edge/Mouse-To-Key 的窗口标题: {titles}")
        out(f"  Edge window hwnd={hwnd}")

        # 让 Edge 窗口置前，并点击页面空白区域让它获得焦点（此时应为 OFF）
        focus_window(hwnd)
        wi.user32.SetCursorPos(600, 480)
        time.sleep(0.25)
        server.clear()
        wi.click("L")
        time.sleep(0.45)
        if wi.user32.GetForegroundWindow() != hwnd:
            focus_window(hwnd)
            wi.click("L")
            time.sleep(0.45)
        if wi.user32.GetForegroundWindow() != hwnd:
            # 打印可见窗口帮助排查
            raise CheckError(f"Edge 窗口未获得前台焦点, fg={wi.user32.GetForegroundWindow()}, want={hwnd}")
        check(True, "Edge 窗口已在前台并获得焦点")

        # ------------------------------------------------------------
        out("\n[1] Edge · OFF：原生鼠标点击 / 右键菜单正常")
        server.clear()
        wi.click("L")
        time.sleep(0.35)
        evs = server.snapshot()
        mouse_types = [e["type"] for e in evs if e.get("type") in ("mousedown", "mouseup", "click", "keydown", "keyup")]
        check("mousedown" in mouse_types and "mouseup" in mouse_types and "click" in mouse_types,
              f"OFF 时左键在 Edge 页面产生原生点击: {mouse_types}")
        check("keydown" not in mouse_types, "OFF 时左键不产生任何键盘事件")

        raw_right = None
        wi.click("R")
        time.sleep(0.45)
        evs = server.snapshot()
        check(any(e.get("type") == "contextmenu" for e in evs), "OFF 时右键在 Edge 页面弹出 contextmenu")
        raw_right = [e["type"] for e in evs]
        out(f"  OFF 右键事件序列: {raw_right}")
        wi.key_down(0x1B)
        time.sleep(0.04)
        wi.key_up(0x1B)
        time.sleep(0.25)

        # ------------------------------------------------------------
        out("\n[2] Edge · 按 F1 开启映射")
        server.clear()
        app_pos = len(read_lines(APP_LOG))
        wi.press_f1()
        time.sleep(0.55)
        check(any("Mapping -> ON" in ln for ln in read_lines(APP_LOG)[app_pos:]),
              "程序日志确认 F1 已切换为 ON")
        time.sleep(0.3)
        evs = server.snapshot()
        key_evs = [e for e in evs if e.get("type") in ("keydown", "keyup")]
        check(len(key_evs) == 0, f"F1 被拦截，Edge 页面没有收到 F1 键盘事件: {key_evs}")
        check(wi.user32.GetForegroundWindow() == hwnd, "开启映射后 Edge 仍保持前台焦点（HUD/气泡不抢焦点）")

        # ------------------------------------------------------------
        out("\n[3] Edge · ON：左键=Space，右键=Z，侧键1=X，侧键2=C（且无原生鼠标事件）")
        # 回到页面顶部，便于验证空格滚动
        wi.key_down(0x24)
        time.sleep(0.03)
        wi.key_up(0x24)  # Home 键：原生回到顶部（此时 ON，不映射 Home）
        time.sleep(0.3)
        server.clear()
        wi.click("L")
        time.sleep(0.45)   # 留出时间让 Space 触发滚动
        wi.click("R")
        wi.click("X1")
        wi.click("X2")
        time.sleep(0.8)
        evs = server.snapshot()
        key_evs = [e for e in evs if e.get("type") in ("keydown", "keyup")]
        mouse_evs = [e for e in evs if e.get("type") in ("mousedown", "mouseup", "click", "auxclick", "contextmenu")]
        scroll_evs = [e for e in evs if e.get("type") == "scroll"]
        out("  Edge key events: " + json.dumps(
            [{k: e.get(k) for k in ("type", "key", "code", "repeat", "isComposing")} for e in key_evs],
            ensure_ascii=False))
        out("  Edge mouse events: " + json.dumps(mouse_evs, ensure_ascii=False))
        out("  Edge scroll events: " + json.dumps(scroll_evs, ensure_ascii=False))

        expected = [
            ("keydown", " ", "Space"), ("keyup", " ", "Space"),
            ("keydown", "z", "KeyZ"), ("keyup", "z", "KeyZ"),
            ("keydown", "x", "KeyX"), ("keyup", "x", "KeyX"),
            ("keydown", "c", "KeyC"), ("keyup", "c", "KeyC"),
        ]
        actual = []
        for e in key_evs:
            key = (e.get("key") or "")
            code = (e.get("code") or "")
            norm_key = key.lower() if len(key) == 1 else key
            actual.append((e.get("type"), norm_key, code))
        check(actual == expected, f"Edge 页面按序收到 Space/Z/X/C 的 keydown+keyup: {actual}")
        check(all(not e.get("repeat") for e in key_evs if e.get("type") == "keydown"),
              "每次按键只触发一次 keydown（repeat=false）")
        check(mouse_evs == [], f"映射开启时 Edge 未收到原生 mousedown/click/contextmenu: {mouse_evs}")
        check(any(e.get("scrollY", 0) > 0 for e in scroll_evs),
              f"左键映射的 Space 在 Edge 中实际触发页面滚动: {scroll_evs}")

        # ------------------------------------------------------------
        out("\n[4] Edge · 再按 F1 关闭：鼠标恢复原生")
        app_pos = len(read_lines(APP_LOG))
        wi.press_f1()
        time.sleep(0.5)
        check(any("Mapping -> OFF" in ln for ln in read_lines(APP_LOG)[app_pos:]),
              "程序日志确认 F1 已切换为 OFF")
        server.clear()
        wi.click("L")
        time.sleep(0.35)
        evs = server.snapshot()
        mtypes = [e["type"] for e in evs if e.get("type") in ("mousedown", "mouseup", "click", "keydown", "keyup")]
        check("mousedown" in mtypes and "mouseup" in mtypes and "click" in mtypes, f"OFF 后 Edge 恢复原生左键点击: {mtypes}")
        check("keydown" not in mtypes and "keyup" not in mtypes, "OFF 后左键不再产生键盘事件")
        server.clear()
        wi.click("R")
        time.sleep(0.45)
        evs = server.snapshot()
        check(any(e.get("type") == "contextmenu" for e in evs), "OFF 后 Edge 恢复右键 contextmenu")
        wi.key_down(0x1B)
        time.sleep(0.04)
        wi.key_up(0x1B)
        time.sleep(0.25)

        # ------------------------------------------------------------
        out("\n[5] Edge · 退出程序：释放输入并恢复原生 F1")
        app_pos = len(read_lines(APP_LOG))
        user32.PostMessageW(wintypes.HWND(app_hwnd), WM_APP_EXIT, 0, 0)
        exited = wait_for(lambda: app_proc.poll() is not None, timeout=5.0)
        check(bool(exited), "退出请求后 Mouse-To-Key Mapping.exe 进程完全退出")
        new_app = read_lines(APP_LOG)[app_pos:]
        check(any("Shutdown complete" in ln for ln in new_app), "托盘/钩子清理完成")
        server.clear()
        wi.press_f1()
        time.sleep(0.3)
        evs = server.snapshot()
        f1_keys = [e for e in evs if e.get("type") in ("keydown", "keyup") and e.get("code") == "F1"]
        check(any(e.get("type") == "keydown" for e in f1_keys),
              f"退出后 F1 恢复原生，Edge 页面收到 F1: {[(e.get('type'), e.get('key')) for e in f1_keys]}")

        out("\n========== EDGE TEST ALL PASSED ==========")
        return 0
    except CheckError as exc:
        out(f"\n[FAIL] {exc}")
        out("\n--- APP LOG ---\n" + "\n".join(read_lines(APP_LOG)))
        return 1
    finally:
        # 关闭测试用 Edge 进程树（独立 profile，不影响用户正在使用的 Edge）
        if edge_pid:
            subprocess.run(["taskkill", "/PID", str(edge_pid), "/T", "/F"],
                           creationflags=CREATE_NO_WINDOW, capture_output=True)
        if app_proc and app_proc.poll() is None:
            try:
                user32.PostMessageW(wintypes.HWND(app_hwnd), WM_APP_EXIT, 0, 0)
                app_proc.wait(timeout=3)
            except Exception:
                app_proc.terminate()
        server.shutdown()
        server.server_close()
        try:
            with open(REPORT_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(report_lines) + "\n")
        except Exception:
            pass


if __name__ == "__main__":
    sys.exit(main())