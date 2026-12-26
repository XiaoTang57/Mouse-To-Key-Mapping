# -*- coding: utf-8 -*-
"""Mouse-To-Key Mapping 2.0 专项端到端测试。

覆盖：
  1. 首次启动自动创建 config.json、设置窗口默认值、保存/恢复默认、关闭到托盘
  2. 配置损坏时自动恢复默认 + 备份 config.json.bad + 弹出提示
  3. 界面保存后关闭/重启仍保持配置；四个鼠标键 × 27 个目标全部真实注入验证
  4. 多鼠标键绑定同一目标的引用计数冲突处理；交叉占用顺序
  5. 映射开启且按住按键时修改配置：安全释放旧键、新配置继续生效（真实鼠标点击设置界面）
  6. 映射关闭恢复原生；退出按钮/退出时释放按键、进程无残留
  7. Microsoft Edge 中自定义映射生效且无原生鼠标事件

用法:
    python tests/test_v2_features.py          # 测试源码版
    python tests/test_v2_features.py --exe    # 测试打包后的 Mouse-To-Key Mapping.exe
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from ctypes import wintypes

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TESTS = os.path.join(ROOT, "tests")
sys.path.insert(0, TESTS)
sys.path.insert(0, os.path.join(ROOT, "src"))

import win_input as wi  # noqa: E402
import test_edge as te  # noqa: E402
import config_store as cs  # noqa: E402

LRESULT = ctypes.c_ssize_t
user32 = ctypes.WinDLL("user32", use_last_error=True)

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetDlgItem.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendMessageW.restype = LRESULT
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.GetWindowRect.restype = wintypes.BOOL
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short

EXE = os.path.join(ROOT, "Mouse-To-Key Mapping.exe")
SRC = os.path.join(ROOT, "src", "momo_plugin.py")
APP_LOG = os.path.join(ROOT, "logs", "mouse_to_key_mapping.log")
CONFIG_PATH = os.path.join(ROOT, "config.json")
BAD_PATH = CONFIG_PATH + ".bad"
PROBE_LOG = os.path.join(TESTS, "probe_events_v2.log")
EDGE_PROFILE = os.path.join(TESTS, "_edge_profile_v2")

CREATE_NO_WINDOW = 0x08000000
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_APP_EXIT = 0x8000 + 3
WM_APP_TRAY = 0x8000 + 1
WM_LBUTTONDBLCLK = 0x0203
WM_LBUTTONUP = 0x0202
BN_CLICKED = 0
CBN_SELCHANGE = 1
BM_CLICK = 0x00F5
CB_GETCURSEL = 0x0147
CB_SETCURSEL = 0x014E
CONFIG_PROMPT_TITLE = "Mouse-To-Key Mapping - 配置提示"
SETTINGS_CLASS = "MoMoPluginSettingsWindow"
HUD_CLASS = "MoMoPluginHudWindow"
MAIN_CLASS = "MoMoPluginHiddenWindow"

IDC_COMBO_IDS = {b: 2001 + i for i, b in enumerate(cs.BUTTON_ORDER)}
IDC_BIND_IDS = {b: 2101 + i for i, b in enumerate(cs.BUTTON_ORDER)}
IDC_BTN_SAVE = 2301
IDC_BTN_DEFAULT = 2302
IDC_BTN_EXIT = 2303

TARGET_KEYS = cs.TARGET_KEYS
BUTTON_ORDER = cs.BUTTON_ORDER
DEFAULT = cs.DEFAULT_MAPPING


class CheckError(AssertionError):
    pass


def check(cond, msg):
    if not cond:
        raise CheckError(msg)
    print(f"  [PASS] {msg}")


def read_lines(path: str) -> list[str]:
    for _ in range(4):
        try:
            if not os.path.exists(path):
                return []
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                return [ln.strip() for ln in f if ln.strip()]
        except OSError:
            time.sleep(0.03)
    return []


def wait_for(pred, timeout: float = 5.0, interval: float = 0.04):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            val = pred()
        except Exception:
            val = None
        if val:
            return val
        time.sleep(interval)
    return None


def read_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["mappings"]


def probe_events(lines: list[str]) -> list[str]:
    return [
        ln for ln in lines
        if ln.startswith("KEY") or ln.startswith("LBUTTON") or ln.startswith("RBUTTON") or ln.startswith("XBUTTON")
    ]


def vk_of(target: str) -> int:
    return 0x20 if target == "Space" else ord(target)


def key_pair(target: str) -> list[str]:
    vk = vk_of(target)
    return [f"KEYDOWN vk=0x{vk:02X}", f"KEYUP vk=0x{vk:02X}"]


def tasklist_momo() -> list[str]:
    r = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq Mouse-To-Key Mapping.exe", "/FO", "CSV", "/NH"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=10,
    )
    text = r.stdout.decode("mbcs", errors="ignore")
    return [ln for ln in text.splitlines() if "Mouse-To-Key Mapping.exe" in ln]


def window_text(hwnd) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def get_settings_hwnd():
    return user32.FindWindowW(SETTINGS_CLASS, None)


def get_settings(visible: bool = True):
    def pred():
        h = get_settings_hwnd()
        if not h:
            return None
        if visible and not user32.IsWindowVisible(h):
            return None
        return int(h)
    return pred


def combo_index(button: str) -> int:
    hwnd = get_settings_hwnd()
    combo = user32.GetDlgItem(hwnd, IDC_COMBO_IDS[button])
    return int(user32.SendMessageW(combo, CB_GETCURSEL, 0, 0))


def combo_select(button: str, target: str, notify: bool = True) -> None:
    hwnd = get_settings_hwnd()
    combo = user32.GetDlgItem(hwnd, IDC_COMBO_IDS[button])
    idx = TARGET_KEYS.index(target)
    user32.SendMessageW(combo, CB_SETCURSEL, idx, 0)
    if notify:
        wparam = (CBN_SELCHANGE << 16) | IDC_COMBO_IDS[button]
        user32.SendMessageW(hwnd, WM_COMMAND, wparam, combo)


def binding_label(button: str) -> str:
    hwnd = get_settings_hwnd()
    label = user32.GetDlgItem(hwnd, IDC_BIND_IDS[button])
    return window_text(label)


def click_button(ctrl_id: int, real: bool = False) -> None:
    hwnd = get_settings_hwnd()
    btn = user32.GetDlgItem(hwnd, ctrl_id)
    if not btn:
        raise CheckError(f"找不到按钮控件 id={ctrl_id}")
    if not real:
        user32.SendMessageW(btn, BM_CLICK, 0, 0)
        return
    rc = wintypes.RECT()
    user32.GetWindowRect(btn, ctypes.byref(rc))
    x = (rc.left + rc.right) // 2
    y = (rc.top + rc.bottom) // 2
    user32.SetCursorPos(x, y)
    time.sleep(0.18)
    hit = user32.WindowFromPoint(wintypes.POINT(x, y))
    if int(hit or 0) != int(btn):
        raise CheckError(f"鼠标未落在按钮上：hit={hit} want={btn} point=({x},{y})")
    wi.click("L", hold=0.07, gap=0.16)
    time.sleep(0.15)


def set_mapping_ui(mapping: dict, real_click: bool = False) -> None:
    for b in BUTTON_ORDER:
        combo_select(b, mapping[b])
    click_button(IDC_BTN_SAVE, real=real_click)
    got = wait_for(lambda: read_config() == mapping, timeout=2.0)
    if not got:
        raise CheckError(f"保存后 config.json 未变为 {mapping}，实际 {read_config()}")


class AppSession:
    def __init__(self, use_exe: bool):
        self.cmd = [EXE] if use_exe else [sys.executable, SRC]
        self.proc = None
        self.hwnd = None
        self.hook_tid = None

    def start(self, wait_settings: bool = True, clear_log: bool = True, timeout: float = 8.0):
        if clear_log and os.path.exists(APP_LOG):
            os.remove(APP_LOG)
        env = os.environ.copy()
        env["MOUSE_TO_KEY_MAPPING_ALLOW_INJECTED"] = "1"
        self.proc = subprocess.Popen(self.cmd, env=env, cwd=ROOT, creationflags=CREATE_NO_WINDOW)
        hooks = wait_for(
            lambda: next((ln for ln in read_lines(APP_LOG) if "Hooks installed" in ln), None),
            timeout=timeout,
        )
        if not hooks:
            raise CheckError("应用未出现 Hooks installed 日志:\n" + "\n".join(read_lines(APP_LOG)))
        self.hwnd = int(re.search(r"hwnd=(\d+)", hooks).group(1))
        self.hook_tid = int(re.search(r"tid=(\d+)", hooks).group(1))
        if wait_settings:
            h = wait_for(get_settings(visible=True), timeout=5.0)
            if not h:
                raise CheckError("设置窗口未显示")
        return hooks

    def stop(self, use_exit_button: bool = False):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            if use_exit_button and get_settings_hwnd():
                try:
                    click_button(IDC_BTN_EXIT)
                except Exception:
                    pass
            try:
                user32.PostMessageW(wintypes.HWND(self.hwnd), WM_APP_EXIT, 0, 0)
            except Exception:
                pass
            ok = wait_for(lambda: self.proc.poll() is not None, timeout=6.0)
            if not ok:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=2)
                except Exception:
                    pass
        self.proc = None

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def log_text(self) -> list[str]:
        return read_lines(APP_LOG)


class ProbeSession:
    def __init__(self, duration: int = 180):
        self.duration = duration
        self.proc = None
        self.hwnd = None

    def start(self):
        if os.path.exists(PROBE_LOG):
            os.remove(PROBE_LOG)
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(TESTS, "input_probe.py"), PROBE_LOG, str(self.duration)],
            cwd=ROOT, creationflags=CREATE_NO_WINDOW,
        )
        ready = wait_for(
            lambda: next((ln for ln in read_lines(PROBE_LOG) if ln.startswith("READY")), None),
            timeout=6.0,
        )
        if not ready:
            raise CheckError("探针窗口未就绪")
        self.hwnd = int(re.search(r"hwnd=(\d+)", ready).group(1))
        wi.user32.SetCursorPos(400, 320)
        time.sleep(0.2)
        # OFF 状态下真实左键点击使探针置前并获得焦点
        wi.click("L")
        time.sleep(0.25)
        if wi.user32.GetForegroundWindow() != self.hwnd:
            wi.user32.SetForegroundWindow(self.hwnd)
            time.sleep(0.2)
            wi.click("L")
            time.sleep(0.2)
        if wi.user32.GetForegroundWindow() != self.hwnd:
            raise CheckError(f"探针窗口未获得前台焦点 fg={wi.user32.GetForegroundWindow()} want={self.hwnd}")

    def pos(self) -> int:
        return len(read_lines(PROBE_LOG))

    def delta(self, pos: int) -> list[str]:
        return probe_events(read_lines(PROBE_LOG)[pos:])

    def wait_count(self, pos: int, n: int, timeout: float = 0.8) -> list[str]:
        wait_for(lambda: len(self.delta(pos)) >= n, timeout=timeout, interval=0.015)
        time.sleep(0.05)
        return self.delta(pos)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=2)
            except Exception:
                pass


def log_has(substr: str, start: int = 0) -> bool:
    return any(substr in ln for ln in read_lines(APP_LOG)[start:])


def focus_probe(probe: "ProbeSession", app: "AppSession | None" = None) -> bool:
    """
    让探针窗口重新回到前台并获得焦点。
    映射 ON 时点击其它窗口会被拦截为键盘事件，无法原生聚焦，因此必要时用 F1 临时关闭映射后点击探针再开启。
    """
    for _ in range(2):
        user32.ShowWindow(wintypes.HWND(probe.hwnd), 9)
        user32.SetForegroundWindow(wintypes.HWND(probe.hwnd))
        user32.BringWindowToTop(wintypes.HWND(probe.hwnd))
        time.sleep(0.2)
        if wi.user32.GetForegroundWindow() == probe.hwnd:
            return True
    if app is not None and app.alive():
        press_f1_expect("OFF")
        wi.user32.SetCursorPos(400, 320)
        time.sleep(0.15)
        wi.click("L")
        time.sleep(0.25)
        if wi.user32.GetForegroundWindow() != probe.hwnd:
            user32.SetForegroundWindow(wintypes.HWND(probe.hwnd))
            time.sleep(0.2)
        ok = wi.user32.GetForegroundWindow() == probe.hwnd
        press_f1_expect("ON")
        return ok
    return wi.user32.GetForegroundWindow() == probe.hwnd


def press_f1_expect(state: str, start_log: int | None = None) -> None:
    st = len(read_lines(APP_LOG)) if start_log is None else start_log
    time.sleep(0.32)  # 避开 0.25s F1 防抖窗口
    wi.press_f1()
    ok = wait_for(lambda: log_has(f"Mapping -> {state}", st), timeout=2.0)
    if not ok:
        raise CheckError(f"F1 未切换到 {state}，日志: {read_lines(APP_LOG)[st:]}")


def reset_runtime_defaults() -> None:
    ok, err = cs.save_config(DEFAULT, CONFIG_PATH)
    if not ok:
        raise CheckError(f"恢复默认配置失败: {err}")
    try:
        if os.path.exists(BAD_PATH):
            os.remove(BAD_PATH)
    except OSError:
        pass


# ---------------------------------------------------------------------------
def phase_ui_and_persistence(use_exe: bool) -> None:
    print("\n[1] 首次启动：自动创建 config.json、设置窗口默认值、保存/恢复默认")
    if os.path.exists(CONFIG_PATH):
        os.remove(CONFIG_PATH)
    if os.path.exists(BAD_PATH):
        os.remove(BAD_PATH)
    app = AppSession(use_exe)
    try:
        app.start(wait_settings=True)
        check(os.path.exists(CONFIG_PATH), "启动时自动创建 D:\\MoMo_Plugin\\config.json")
        check(read_config() == DEFAULT, "自动创建的文件内容为默认映射 Space/Z/X/C")
        check(log_has("Config: status=created"), "日志记录配置状态为 created")
        st_hwnd = get_settings_hwnd()
        check(bool(st_hwnd) and bool(user32.IsWindowVisible(st_hwnd)), "启动后设置窗口可见")
        check(window_text(st_hwnd) == "Mouse-To-Key Mapping 设置", f"设置窗口标题正确: {window_text(st_hwnd)}")
        check(all(user32.GetDlgItem(st_hwnd, IDC_COMBO_IDS[b]) for b in BUTTON_ORDER), "四个鼠标按键行均有下拉框")
        default_idx = {b: TARGET_KEYS.index(DEFAULT[b]) for b in BUTTON_ORDER}
        check(all(combo_index(b) == default_idx[b] for b in BUTTON_ORDER),
              "四个下拉框默认选中 Space / Z / X / C")
        check(all(binding_label(b) == DEFAULT[b] for b in BUTTON_ORDER),
              "当前生效列显示 Space / Z / X / C")

        print("\n[2] 修改下拉框后点击「保存配置」才生效，且只影响被修改的按键")
        lpos = len(read_lines(APP_LOG))
        combo_select("L", "M")
        time.sleep(0.15)
        check(read_config() == DEFAULT, "仅修改下拉框未点击保存时 config.json 不变（保存后生效）")
        check(not log_has("Config saved:", lpos), "未点击保存时不会写入配置")
        click_button(IDC_BTN_SAVE)
        saved = wait_for(lambda: read_config() == {"L": "M", "R": "Z", "X1": "X", "X2": "C"}, timeout=2.0)
        check(bool(saved), f"保存后仅左键变为 M，其余保持 Z/X/C: {read_config()}")
        check(log_has("Config saved: L=M, R=Z, X1=X, X2=C (applied=True)", lpos),
              "日志确认配置已保存并实时应用")
        check(log_has("Mapping config applied: L=M, R=Z, X1=X, X2=C (reason=settings_save)", lpos),
              "钩子线程收到并应用新映射")
        check(binding_label("L") == "M" and binding_label("R") == "Z"
              and binding_label("X1") == "X" and binding_label("X2") == "C",
              "界面「当前生效」列同步更新为 M/Z/X/C")

        print("\n[3] 恢复默认配置按钮")
        dpos = len(read_lines(APP_LOG))
        click_button(IDC_BTN_DEFAULT)
        restored = wait_for(lambda: read_config() == DEFAULT, timeout=2.0)
        check(bool(restored), "点击恢复默认后 config.json 回到 Space/Z/X/C")
        check(combo_index("L") == TARGET_KEYS.index("Space"), "恢复默认后左键下拉框回到 Space")
        check(all(binding_label(b) == DEFAULT[b] for b in BUTTON_ORDER), "恢复默认后当前生效标签全部更新")
        check(log_has("Config restored to defaults: L=Space, R=Z, X1=X, X2=C (applied=True)", dpos),
              "日志确认已恢复默认并应用")
        check(log_has("Mapping config applied: L=Space, R=Z, X1=X, X2=C (reason=settings_restore_defaults)", dpos),
              "钩子线程已应用默认映射")

        print("\n[4] 关闭设置窗口只隐藏到托盘；托盘双击可重新打开")
        user32.PostMessageW(wintypes.HWND(st_hwnd), WM_CLOSE, 0, 0)
        hidden = wait_for(lambda: not user32.IsWindowVisible(st_hwnd), timeout=2.0)
        check(bool(hidden), "点击窗口关闭按钮后设置窗口隐藏")
        check(app.alive() and bool(user32.FindWindowW(MAIN_CLASS, "Mouse-To-Key Mapping")), "隐藏设置窗口后程序仍在托盘后台运行")
        check(log_has("Settings window hidden"), "日志记录设置窗口隐藏到托盘")
        user32.PostMessageW(wintypes.HWND(app.hwnd), WM_APP_TRAY, 1, WM_LBUTTONDBLCLK)
        shown = wait_for(lambda: bool(user32.IsWindowVisible(st_hwnd)), timeout=2.0)
        check(bool(shown), "托盘图标双击可重新显示设置窗口")

        print("\n[5] 设置窗口「退出程序」按钮：彻底退出")
        xpos = len(read_lines(APP_LOG))
        click_button(IDC_BTN_EXIT)
        exited = wait_for(lambda: app.proc.poll() is not None, timeout=5.0)
        check(bool(exited), "点击退出程序后进程在 5 秒内退出")
        check(log_has("Shutdown complete", xpos) and log_has("Hook thread stopped", xpos),
              "退出时钩子线程停止、窗口与托盘清理完成")
        app.proc = None
    finally:
        app.stop()


def phase_corrupt_config(use_exe: bool) -> None:
    print("\n[6] 配置损坏：自动恢复默认、备份 .bad 并给出提示")
    corrupt_text = '{ "version": 2, "mappings": { BROKEN JSON'
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        f.write(corrupt_text)
    if os.path.exists(BAD_PATH):
        os.remove(BAD_PATH)
    app = AppSession(use_exe)
    try:
        app.start(wait_settings=False)
        dlg = wait_for(
            lambda: (lambda h: int(h) if h and user32.IsWindowVisible(h) else None)(
                user32.FindWindowW("#32770", CONFIG_PROMPT_TITLE)
            ),
            timeout=5.0,
        )
        check(bool(dlg) and bool(user32.IsWindowVisible(dlg)), "启动时弹出「Mouse-To-Key Mapping - 配置提示」提示框")
        check(read_config() == DEFAULT, "损坏的 config.json 已恢复为默认映射")
        check(os.path.exists(BAD_PATH), "原损坏文件已备份为 config.json.bad")
        with open(BAD_PATH, "r", encoding="utf-8") as f:
            bad_text = f.read()
        check(bad_text == corrupt_text, "config.json.bad 完整保留原损坏内容")
        check(log_has("Config: status=recovered") and log_has("配置文件损坏或内容无效"), "日志记录损坏恢复")
        user32.PostMessageW(wintypes.HWND(dlg), WM_CLOSE, 0, 0)
        st = wait_for(get_settings(visible=True), timeout=4.0)
        check(bool(st), "关闭提示框后设置窗口正常显示")
        check(read_config() == DEFAULT, "恢复后的 config.json 可正常读取")
    finally:
        app.stop()
        reset_runtime_defaults()


def phase_custom_mapping_and_conflicts(use_exe: bool) -> None:
    print("\n[7] 自定义映射：保存后退出重启，配置与行为保持")
    reset_runtime_defaults()
    app = AppSession(use_exe)
    probe = ProbeSession(duration=200)
    try:
        app.start(wait_settings=True)
        # 先只修改左键，验证不影响其他三个按键
        set_mapping_ui({"L": "B", "R": "Z", "X1": "X", "X2": "C"})
        check(read_config() == {"L": "B", "R": "Z", "X1": "X", "X2": "C"},
              "仅修改左键为 B 时，右键/侧键1/侧键2 仍为 Z/X/C")
        # 再设置其余三个，形成完整自定义配置
        set_mapping_ui({"L": "B", "R": "Q", "X1": "Space", "X2": "Y"})
        check(read_config() == {"L": "B", "R": "Q", "X1": "Space", "X2": "Y"},
              "四个按键可分别独立保存为 B / Q / Space / Y")
        click_button(IDC_BTN_EXIT)
        exited = wait_for(lambda: app.proc.poll() is not None, timeout=5.0)
        check(bool(exited), "保存自定义配置后点击退出，程序完全退出")
        app.proc = None

        # 重新启动：配置应自动读取，不允许恢复默认
        app.start(wait_settings=True)
        check(log_has("Config: status=loaded") and
              log_has("mapping=[L=B, R=Q, X1=Space, X2=Y]"),
              "重新启动后从 config.json 读取到自定义配置（未回退默认）")
        check(combo_index("L") == TARGET_KEYS.index("B") and
              combo_index("R") == TARGET_KEYS.index("Q") and
              combo_index("X1") == TARGET_KEYS.index("Space") and
              combo_index("X2") == TARGET_KEYS.index("Y"),
              "重启后设置界面下拉框正确回显 B / Q / Space / Y")
        check(all(binding_label(b) == {"L": "B", "R": "Q", "X1": "Space", "X2": "Y"}[b] for b in BUTTON_ORDER),
              "重启后当前生效列显示持久化的映射")

        probe.start()
        press_f1_expect("ON")
        pos = probe.pos()
        for b in BUTTON_ORDER:
            wi.click(b)
            time.sleep(0.06)
        evs = probe.wait_count(pos, 8)
        expected = key_pair("B") + key_pair("Q") + key_pair("Space") + key_pair("Y")
        check(evs == expected, f"ON 时四键按自定义映射输出 B/Q/Space/Y 且无鼠标事件: {evs}")

        print("\n[8] 穷举验证：四个鼠标按键 × A-Z + Space 共 108 种绑定")
        failures = []
        for button in BUTTON_ORDER:
            for target in TARGET_KEYS:
                mapping = dict(DEFAULT)
                mapping[button] = target
                for b in BUTTON_ORDER:
                    combo_select(b, mapping[b])
                click_button(IDC_BTN_SAVE)
                # BM_CLICK 同步执行；钩子线程已在返回前完成映射切换
                p = probe.pos()
                wi.click(button, hold=0.02, gap=0.04)
                got = probe.wait_count(p, 2, timeout=0.6)
                want = key_pair(target)
                if got != want:
                    failures.append((button, target, want, got))
                    if len(failures) >= 5:
                        break
            if len(failures) >= 5:
                break
        check(not failures, f"108 种绑定全部按预期输出对应键盘事件（失败项: {failures[:3]}）")
        # 恢复默认并验证
        click_button(IDC_BTN_DEFAULT)
        ok_def = wait_for(lambda: read_config() == DEFAULT, timeout=2.0)
        check(bool(ok_def), "穷举测试后恢复默认配置成功")

        print("\n[9] 多鼠标键绑定同一目标：引用计数冲突安全")
        all_a = {"L": "A", "R": "A", "X1": "A", "X2": "A"}
        set_mapping_ui(all_a)
        p = probe.pos()
        for b in BUTTON_ORDER:
            wi.mouse_down(b)
            time.sleep(0.05)
        for b in BUTTON_ORDER:
            wi.mouse_up(b)
            time.sleep(0.05)
        evs = probe.wait_count(p, 2)
        check(evs == key_pair("A"),
              f"四键同绑 A：同时按住再依次释放，只产生一次 A down/up: {evs}")
        # 再次单击确认无粘键
        p = probe.pos()
        wi.click("L")
        evs = probe.wait_count(p, 2)
        check(evs == key_pair("A"), f"冲突释放后再次点击左键仍正常输出 A: {evs}")

        mixed = {"L": "A", "R": "B", "X1": "A", "X2": "B"}
        set_mapping_ui(mixed)
        p = probe.pos()
        seq_down = ("L", "R", "X1", "X2")
        seq_up = ("L", "X1", "R", "X2")
        for b in seq_down:
            wi.mouse_down(b)
            time.sleep(0.05)
        for b in seq_up:
            wi.mouse_up(b)
            time.sleep(0.05)
        evs = probe.wait_count(p, 4)
        expected_mixed = [
            "KEYDOWN vk=0x41", "KEYDOWN vk=0x42",
            "KEYUP vk=0x41", "KEYUP vk=0x42",
        ]
        check(evs == expected_mixed,
              f"交叉占用（L/X1→A，R/X2→B）顺序正确且不提前释放: {evs}")

        print("\n[10] 映射开启且按住按键时修改配置：安全释放旧键 + 真实鼠标点击设置界面")
        set_mapping_ui({"L": "Space", "R": "A", "X1": "X", "X2": "C"})
        p = probe.pos()
        wi.mouse_down("R")  # 右键当前映射为 A，保持按住
        held = probe.wait_count(p, 1)
        check(held == ["KEYDOWN vk=0x41"], f"按住右键已发送 A KeyDown: {held}")
        # 在界面上把右键改为 K（尚未保存）
        combo_select("R", "K")
        time.sleep(0.1)
        check(read_config()["R"] == "A", "仅修改下拉框时配置文件仍为旧值 A")
        # 映射 ON 状态下用真实鼠标左键点击「保存配置」（设置界面内的点击应保持原生）
        lpos = len(read_lines(APP_LOG))
        click_button(IDC_BTN_SAVE, real=True)
        saved = wait_for(lambda: read_config() == {"L": "Space", "R": "K", "X1": "X", "X2": "C"}, timeout=2.0)
        check(bool(saved), "映射 ON 时真实左键点击保存成功，配置更新为 R=K")
        check(log_has("Config saved: L=Space, R=K, X1=X, X2=C (applied=True)", lpos),
              "日志确认 ON 状态下保存并应用成功")
        # 真实点击设置窗口后焦点已转移到设置窗口，旧键 A 的 KeyUp 会投递给当前前台（设置窗口）；
        # 探针不应收到任何 Space，同时全局按键状态与日志必须证明 A 已被释放。
        time.sleep(0.2)
        evs = probe.delta(p)
        check(evs == ["KEYDOWN vk=0x41"],
              f"设置界面内真实左键点击未触发映射 Space、探针未收到额外按键: {evs}")
        released_log = wait_for(lambda: log_has("Released held keys: ['A']", lpos), timeout=1.5)
        a_down = bool(user32.GetAsyncKeyState(0x41) & 0x8000)
        check(bool(released_log) and not a_down,
              f"保存瞬间已按住的旧键 A 被安全释放（日志已记录释放、全局按键状态已弹起，未卡键）")
        # 抬起物理右键（映射已切换且状态清空，应放行原生抬起）
        wi.mouse_up("R")
        time.sleep(0.15)
        check(probe.delta(p) == ["KEYDOWN vk=0x41"], "配置切换后抬起仍按住的右键不会产生重复 KeyUp")
        # 让探针重新回到前台（ON 状态下点击探针不会原生聚焦，必要时通过 F1 临时关闭后点击）
        check(focus_probe(probe, app) and wi.user32.GetForegroundWindow() == probe.hwnd,
              "探针窗口重新获得前台焦点")
        time.sleep(0.3)
        p = probe.pos()
        wi.user32.SetCursorPos(400, 320)
        time.sleep(0.12)
        wi.click("R")
        evs = probe.wait_count(p, 2)
        check(evs == key_pair("K"), f"新配置立即生效：再次点击右键输出 K: {evs}")

        click_button(IDC_BTN_DEFAULT)
        wait_for(lambda: read_config() == DEFAULT, timeout=2.0)

        print("\n[11] 退出程序：所有输入恢复；F1 原生；无残留进程")
        # 再按住右键（默认映射为 Z），用真实左键点击「退出程序」
        p = probe.pos()
        wi.mouse_down("R")
        held = probe.wait_count(p, 1)
        check(held == ["KEYDOWN vk=0x5A"], f"退出前右键映射 Z 处于按下状态: {held}")
        xpos = len(read_lines(APP_LOG))
        click_button(IDC_BTN_EXIT, real=True)
        exited = wait_for(lambda: app.proc.poll() is not None, timeout=5.0)
        check(bool(exited), "映射 ON 时点击退出程序，进程在 5 秒内退出")
        time.sleep(0.25)
        evs = probe.delta(p)
        check(evs in (["KEYDOWN vk=0x5A"], ["KEYDOWN vk=0x5A", "KEYUP vk=0x5A"]),
              f"退出时不会产生重复按键事件: {evs}")
        z_down = bool(user32.GetAsyncKeyState(0x5A) & 0x8000)
        check(log_has("Released held keys: ['Z']", xpos) and not z_down,
              f"退出时自动释放已按住的 Z（日志记录释放、全局按键状态已弹起，未留下卡键）：探针事件 {evs}")
        check(log_has("Hook thread stopped", xpos) and log_has("Shutdown complete", xpos),
              "钩子已卸载、窗口与托盘清理完成")
        app.proc = None
        wi.mouse_up("R")
        time.sleep(0.15)
        # 将探针重新置前并获得焦点，再验证 F1 是否原生传递
        user32.ShowWindow(wintypes.HWND(probe.hwnd), 9)  # SW_RESTORE
        user32.SetForegroundWindow(wintypes.HWND(probe.hwnd))
        user32.BringWindowToTop(wintypes.HWND(probe.hwnd))
        wi.user32.SetCursorPos(400, 320)
        time.sleep(0.2)
        wi.click("L")
        time.sleep(0.25)
        if wi.user32.GetForegroundWindow() != probe.hwnd:
            user32.SetForegroundWindow(wintypes.HWND(probe.hwnd))
            time.sleep(0.2)
            wi.click("L")
            time.sleep(0.2)
        p = probe.pos()
        wi.key_down(0x70)
        time.sleep(0.05)
        wi.key_up(0x70)
        time.sleep(0.25)
        evs = probe.delta(p)
        check(evs == ["KEYDOWN vk=0x70", "KEYUP vk=0x70"],
              f"程序退出后 F1 恢复原生、钩子彻底停止: {evs}")
        if use_exe:
            check(tasklist_momo() == [], "tasklist 中无 Mouse-To-Key Mapping.exe 残留进程")
    finally:
        probe.stop()
        app.stop()
        reset_runtime_defaults()


def phase_mapping_off_and_restart_basic(use_exe: bool) -> None:
    print("\n[12] 映射 OFF：四键恢复原生鼠标事件")
    app = AppSession(use_exe)
    probe = ProbeSession(duration=60)
    try:
        app.start(wait_settings=True)
        probe.start()
        # 启动默认 OFF：四键原生
        p = probe.pos()
        for b in BUTTON_ORDER:
            wi.click(b)
        evs = probe.wait_count(p, 8)
        expected_native = [
            "LBUTTONDOWN", "LBUTTONUP", "RBUTTONDOWN", "RBUTTONUP",
            "XBUTTON1_DOWN", "XBUTTON1_UP", "XBUTTON2_DOWN", "XBUTTON2_UP",
        ]
        check(evs == expected_native, f"默认 OFF 时四键均为原生鼠标事件、无键盘事件: {evs}")
        # 按 F1 开启再按 F1 关闭
        press_f1_expect("ON")
        p = probe.pos()
        wi.click("L")
        evs = probe.wait_count(p, 2)
        check(evs == key_pair("Space"), f"F1 开启后左键映射 Space 正常: {evs}")
        press_f1_expect("OFF")
        p = probe.pos()
        wi.click("L")
        evs = probe.wait_count(p, 2)
        check(evs == ["LBUTTONDOWN", "LBUTTONUP"], f"再次按 F1 关闭后左键恢复原生: {evs}")
    finally:
        probe.stop()
        app.stop()


def phase_edge_custom(use_exe: bool) -> None:
    print("\n[13] Microsoft Edge：自定义映射（Q / Space / W / Y）实际生效")
    edge = next((p for p in te.EDGE_CANDIDATES if os.path.exists(p)), None)
    if not edge:
        print("  [SKIP] 未找到 Microsoft Edge")
        return
    if not use_exe:
        # Edge 测试针对最终打包版更有意义；源码模式仍可运行
        pass
    custom = {"L": "Q", "R": "Space", "X1": "W", "X2": "Y"}
    ok, err = cs.save_config(custom, CONFIG_PATH)
    if not ok:
        raise CheckError(f"写自定义配置失败: {err}")
    if os.path.exists(EDGE_PROFILE):
        shutil.rmtree(EDGE_PROFILE, ignore_errors=True)

    server = te.TestServer(("127.0.0.1", 0))
    port = server.server_address[1]
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()
    url = f"http://127.0.0.1:{port}/page"

    app = AppSession(use_exe)
    edge_proc = None
    edge_pid = None
    try:
        app.start(wait_settings=True)
        edge_args = [
            edge,
            f"--user-data-dir={EDGE_PROFILE}",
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
        edge_proc = subprocess.Popen(edge_args, cwd=ROOT)
        edge_pid = edge_proc.pid
        loaded = wait_for(lambda: any(e.get("type") == "load" for e in server.snapshot()),
                          timeout=25.0, interval=0.2)
        check(bool(loaded), "Edge 已打开本地测试页并加载完成")
        hwnd = wait_for(lambda: te.find_window("Mouse-To-Key Mapping Edge Test"), timeout=10.0, interval=0.2)
        if not hwnd:
            raise CheckError("未找到 Edge 测试窗口")
        te.focus_window(hwnd)
        wi.user32.SetCursorPos(600, 480)
        time.sleep(0.25)
        server.clear()
        wi.click("L")
        time.sleep(0.45)
        if wi.user32.GetForegroundWindow() != hwnd:
            te.focus_window(hwnd)
            wi.click("L")
            time.sleep(0.45)
        if wi.user32.GetForegroundWindow() != hwnd:
            raise CheckError(f"Edge 未获得前台焦点 fg={wi.user32.GetForegroundWindow()} want={hwnd}")

        # OFF 左键原生
        server.clear()
        wi.click("L")
        time.sleep(0.35)
        evs = server.snapshot()
        mtypes = [e["type"] for e in evs if e.get("type") in ("mousedown", "mouseup", "click", "keydown", "keyup")]
        check("mousedown" in mtypes and "click" in mtypes and "keydown" not in mtypes,
              f"Edge OFF 时左键原生点击、无键盘事件: {mtypes}")
        wi.user32.SetCursorPos(600, 480)
        time.sleep(0.1)
        server.clear()
        press_f1_expect("ON")
        time.sleep(0.35)
        check(all(e.get("code") != "F1" for e in server.snapshot()), "Edge 中 F1 被拦截，页面未收到 F1")
        server.clear()
        for b in BUTTON_ORDER:
            wi.click(b)
            time.sleep(0.08)
        time.sleep(0.8)
        evs = server.snapshot()
        key_evs = [e for e in evs if e.get("type") in ("keydown", "keyup")]
        mouse_evs = [e for e in evs if e.get("type") in ("mousedown", "mouseup", "click", "auxclick", "contextmenu")]
        actual = []
        for e in key_evs:
            key = e.get("key") or ""
            code = e.get("code") or ""
            norm_key = key.lower() if len(key) == 1 else key
            actual.append((e.get("type"), norm_key, code))
        expected = [
            ("keydown", "q", "KeyQ"), ("keyup", "q", "KeyQ"),
            ("keydown", " ", "Space"), ("keyup", " ", "Space"),
            ("keydown", "w", "KeyW"), ("keyup", "w", "KeyW"),
            ("keydown", "y", "KeyY"), ("keyup", "y", "KeyY"),
        ]
        check(actual == expected, f"Edge 收到自定义映射 Q/Space/W/Y 的 down+up 且顺序正确: {actual}")
        check(mouse_evs == [], f"自定义映射开启时 Edge 未收到任何原生鼠标事件: {mouse_evs}")
        check(all(not e.get("repeat") for e in key_evs if e.get("type") == "keydown"),
              "Edge 中每个自定义按键只触发一次 keydown（repeat=false）")

        press_f1_expect("OFF")
        server.clear()
        wi.click("L")
        time.sleep(0.35)
        evs = server.snapshot()
        mtypes = [e["type"] for e in evs if e.get("type") in ("mousedown", "mouseup", "click", "keydown", "keyup")]
        check("mousedown" in mtypes and "click" in mtypes and "keydown" not in mtypes,
              f"Edge 中按 F1 关闭后左键恢复原生点击: {mtypes}")
        user32.PostMessageW(wintypes.HWND(app.hwnd), WM_APP_EXIT, 0, 0)
        gone = wait_for(lambda: app.proc.poll() is not None, timeout=5.0)
        check(bool(gone), "Edge 测试结束后程序退出且无残留")
        app.proc = None
    finally:
        if edge_pid:
            subprocess.run(["taskkill", "/PID", str(edge_pid), "/T", "/F"],
                           creationflags=CREATE_NO_WINDOW, capture_output=True)
        app.stop()
        try:
            server.shutdown()
            server.server_close()
        except Exception:
            pass
        shutil.rmtree(EDGE_PROFILE, ignore_errors=True)
        reset_runtime_defaults()


def main() -> int:
    use_exe = "--exe" in sys.argv
    mode = "EXE" if use_exe else "SOURCE"
    print(f"========== Mouse-To-Key Mapping 2.0 FEATURE TEST ({mode}) ==========")
    if use_exe and not os.path.exists(EXE):
        print("Mouse-To-Key Mapping.exe 不存在，请先打包")
        return 2

    os.makedirs(os.path.join(ROOT, "logs"), exist_ok=True)
    backup_bytes = None
    if os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "rb") as f:
            backup_bytes = f.read()

    # 测试开始前确保没有残留实例
    if tasklist_momo():
        print("[setup] 发现残留 Mouse-To-Key Mapping.exe 进程，测试终止")
        return 2
    if not use_exe:
        h = user32.FindWindowW(MAIN_CLASS, "Mouse-To-Key Mapping")
        if h:
            user32.PostMessageW(wintypes.HWND(h), WM_APP_EXIT, 0, 0)
            wait_for(lambda: not user32.FindWindowW(MAIN_CLASS, "Mouse-To-Key Mapping"), timeout=4.0)

    try:
        reset_runtime_defaults()
        phase_ui_and_persistence(use_exe)
        phase_corrupt_config(use_exe)
        phase_custom_mapping_and_conflicts(use_exe)
        phase_mapping_off_and_restart_basic(use_exe)
        phase_edge_custom(use_exe)
        print("\n========== V2 FEATURE TEST ALL PASSED ==========")
        return 0
    except CheckError as exc:
        print(f"\n[FAIL] {exc}")
        print("\n--- APP LOG (tail) ---\n" + "\n".join(read_lines(APP_LOG)[-60:]))
        print("\n--- PROBE LOG (tail) ---\n" + "\n".join(read_lines(PROBE_LOG)[-40:]))
        return 1
    finally:
        # 清理测试进程与临时文件，恢复测试前的配置文件
        for ln in tasklist_momo():
            try:
                pid = ln.split('","')[1].strip('"')
                subprocess.run(["taskkill", "/PID", pid, "/F"], capture_output=True, creationflags=CREATE_NO_WINDOW)
            except Exception:
                pass
        h = user32.FindWindowW(MAIN_CLASS, "Mouse-To-Key Mapping")
        if h:
            try:
                user32.PostMessageW(wintypes.HWND(h), WM_APP_EXIT, 0, 0)
            except Exception:
                pass
            time.sleep(1.0)
        if backup_bytes is not None:
            with open(CONFIG_PATH, "wb") as f:
                f.write(backup_bytes)
        else:
            reset_runtime_defaults()
        for p in (PROBE_LOG, BAD_PATH):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except OSError:
                pass
        shutil.rmtree(EDGE_PROFILE, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())